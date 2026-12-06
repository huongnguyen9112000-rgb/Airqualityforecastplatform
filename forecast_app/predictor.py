# File: forecast_app/predictor.py
import json
from pathlib import Path
from typing import Any
import joblib
import pandas as pd

from forecast_app.buffer import StationObservationBuffer
from forecast_app.feature_builder import build_latest_feature_row


def classify_pm25_aqi(pm25: float) -> str:
    if pm25 <= 12.0:
        return "Good"
    if pm25 <= 35.4:
        return "Moderate"
    if pm25 <= 55.4:
        return "Unhealthy for Sensitive Groups"
    if pm25 <= 150.4:
        return "Unhealthy"
    if pm25 <= 250.4:
        return "Very Unhealthy"
    return "Hazardous"

class WarmingUpError(Exception):
    """Buffer của trạm chưa đủ số giờ tối thiểu để tạo lag/rolling."""

    def __init__(self, station: str, have: int, need: int) -> None:
        super().__init__(f"Trạm '{station}' đang warming_up: có {have}/{need} giờ dữ liệu.")
        self.station, self.have, self.need = station, have, need
class AirQualityPredictor:
    def __init__(
        self,
        model_path: Path,
        feature_columns_path: Path,
        metrics_path: Path | None = None,
        min_history: int = 25,
        model_version: str = "rf-ensemble-v1",
    ) -> None:
        self.min_history = min_history
        self.model_version = model_version
        self.model_path = model_path
        self.feature_columns_path = feature_columns_path
        self.metrics_path = metrics_path

        self.model: Any = None
        self.feature_columns: list[str] = []
        self.metrics_summary: dict[str, Any] | None = None
        self.model_name: str = "unknown"   

    def load(self) -> None:
        if not self.model_path.exists():
            raise FileNotFoundError(
                f"Không tìm thấy {self.model_path}. Hãy chạy python training/train_models.py trước."
            )
        if not self.feature_columns_path.exists():
            raise FileNotFoundError(f"Không tìm thấy {self.feature_columns_path}.")

        self.model = joblib.load(self.model_path)
        self.feature_columns = json.loads(self.feature_columns_path.read_text(encoding="utf-8"))

        if self.metrics_path and self.metrics_path.exists():
            metrics_data = json.loads(self.metrics_path.read_text(encoding="utf-8"))
            self.model_name = str(metrics_data.get("best_model", type(self.model).__name__))
            self.metrics_summary = {
                "best_model": metrics_data.get("best_model"),
                "test_overall": metrics_data.get("test_overall"),
                "test_baseline_lag1": metrics_data.get("test_baseline_lag1"),
            }
        else:
            self.model_name = type(self.model).__name__

    @property
    def is_loaded(self) -> bool:
        return self.model is not None and len(self.feature_columns) > 0

    def predict_station(self, station: str, buffer: StationObservationBuffer) -> dict[str, Any]:
        if not self.is_loaded:
            self.load()

        df_station = buffer.get_station_dataframe(station)
        if df_station.empty:
            raise KeyError(f"Chưa có dữ liệu quan trắc cho trạm '{station}'.")
        if len(df_station) < self.min_history:
            raise WarmingUpError(station.strip(), len(df_station), self.min_history)
        X_latest = build_latest_feature_row(df_station, self.feature_columns)
        pred_val = float(self.model.predict(X_latest)[0])
        pred_pm25 = max(0.0, round(pred_val, 2))

        obs_time = pd.to_datetime(df_station["source_datetime"].iloc[-1]).to_pydatetime()
        forecast_time = (pd.Timestamp(obs_time) + pd.Timedelta(hours=1)).to_pydatetime()

        latest_pm25_raw = df_station["pm25"].iloc[-1] if "pm25" in df_station.columns else None
        current_pm25 = None if pd.isna(latest_pm25_raw) else round(float(latest_pm25_raw), 2)

        return {
            "station": station.strip(),
            "observation_time": obs_time,
            "forecast_for_time": forecast_time,
            "current_pm25": current_pm25,
            "predicted_pm25_t1": pred_pm25,
            "aqi_category": classify_pm25_aqi(pred_pm25),
            "model_name": self.model_name,
            "history_points": int(len(df_station)),
            "used_features_count": int(len(self.feature_columns)),
        }