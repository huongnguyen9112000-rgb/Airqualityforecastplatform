# File: forecast_app/scenario.py
"""Mô phỏng kịch bản: đổi vài giá trị hiện tại của một trạm rồi hỏi lại mô hình.

Chỉ đổi các giá trị ở giờ mới nhất (PM2.5, các chất ô nhiễm khác, thời tiết). Các đặc trưng lịch sử
(lag, trung bình trượt) giữ nguyên từ dữ liệu thật của trạm.
"""
import math
from typing import Any

import pandas as pd

from forecast_app.buffer import StationObservationBuffer
from forecast_app.feature_builder import ALIASES, build_latest_feature_row
from forecast_app.predictor import AirQualityPredictor, WarmingUpError, classify_pm25_aqi

# key: (nhãn, đơn vị, nhỏ nhất, lớn nhất, bước)
FIELDS: dict[str, tuple[str, str, float, float, float]] = {
    "pm25": ("PM2.5", "µg/m³", 0, 800, 1),
    "pm10": ("PM10", "µg/m³", 0, 1000, 1),
    "no2": ("NO₂", "µg/m³", 0, 300, 1),
    "so2": ("SO₂", "µg/m³", 0, 300, 1),
    "co": ("CO", "µg/m³", 0, 10000, 100),
    "o3": ("O₃", "µg/m³", 0, 400, 1),
    "temperature": ("Nhiệt độ", "°C", -25, 42, 0.5),
    "pressure": ("Áp suất", "hPa", 980, 1045, 1),
    "dew_point": ("Điểm sương", "°C", -35, 28, 0.5),
    "rain": ("Lượng mưa", "mm", 0, 60, 0.1),
    "wind_speed": ("Tốc độ gió", "m/s", 0, 15, 0.1),
}


def field_meta() -> list[dict[str, Any]]:
    return [
        {"key": k, "label": v[0], "unit": v[1], "min": v[2], "max": v[3], "step": v[4]}
        for k, v in FIELDS.items()
    ]


def clean_values(raw: dict[str, Any]) -> dict[str, float]:
    """Kiểm tra giá trị người dùng gửi lên. Báo ValueError nếu sai."""
    if not raw:
        raise ValueError("Chưa có giá trị nào để mô phỏng.")
    out: dict[str, float] = {}
    for key, value in raw.items():
        if key not in FIELDS:
            raise ValueError(f"Không hỗ trợ trường '{key}'.")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Giá trị của '{key}' không phải số.") from None
        if not math.isfinite(number):
            raise ValueError(f"Giá trị của '{key}' không hợp lệ.")
        _, _, lo, hi, _ = FIELDS[key]
        if not lo <= number <= hi:
            raise ValueError(f"'{key}' phải nằm trong khoảng {lo} đến {hi}.")
        out[key] = number
    return out


def _canonical_value(row: pd.Series, key: str) -> float | None:
    candidates = [key] + [short for short, full in ALIASES.items() if full == key]
    for name in candidates:
        if name in row.index:
            value = pd.to_numeric(row[name], errors="coerce")
            if pd.notna(value):
                return float(value)
    return None


def current_values(buffer: StationObservationBuffer, station: str) -> dict[str, Any]:
    df = buffer.get_station_dataframe(station)
    if df.empty:
        raise KeyError(f"Chưa có dữ liệu quan trắc cho trạm '{station}'.")
    last = df.iloc[-1]
    return {
        "station": station.strip(),
        "observation_time": pd.to_datetime(last["source_datetime"]).to_pydatetime(),
        "values": {key: _canonical_value(last, key) for key in FIELDS},
        "fields": field_meta(),
    }


def _predict_all(predictor: AirQualityPredictor, X: pd.DataFrame) -> dict[str, Any]:
    p1 = max(0.0, round(float(predictor.model.predict(X)[0]), 2))
    outlook = []
    for hours, model in sorted(predictor.horizon_models.items()):
        v = max(0.0, round(float(model.predict(X)[0]), 2))
        outlook.append({"horizon_hours": hours, "predicted_pm25": v, "aqi_category": classify_pm25_aqi(v)})
    return {"predicted_pm25_t1": p1, "aqi_category": classify_pm25_aqi(p1), "outlook": outlook}


def run_scenario(
    predictor: AirQualityPredictor,
    buffer: StationObservationBuffer,
    station: str,
    values: dict[str, float],
) -> dict[str, Any]:
    if not predictor.is_loaded:
        predictor.load()
    df = buffer.get_station_dataframe(station)
    if df.empty:
        raise KeyError(f"Chưa có dữ liệu quan trắc cho trạm '{station}'.")
    if len(df) < predictor.min_history:
        raise WarmingUpError(station.strip(), len(df), predictor.min_history)

    X_base = build_latest_feature_row(df, predictor.feature_columns)
    base = _predict_all(predictor, X_base)

    changed = df.copy()
    last_idx = changed.index[-1]
    for key, number in values.items():
        changed[key] = pd.to_numeric(changed[key], errors="coerce") if key in changed.columns else float("nan")
        changed.loc[last_idx, key] = number
        for short, full in ALIASES.items():  # giữ cột viết tắt (nếu có) khớp với giá trị mới
            if full == key and short in changed.columns:
                changed[short] = pd.to_numeric(changed[short], errors="coerce")
                changed.loc[last_idx, short] = number
    X_new = build_latest_feature_row(changed, predictor.feature_columns)
    scenario = _predict_all(predictor, X_new)

    return {
        "station": station.strip(),
        "observation_time": pd.to_datetime(df["source_datetime"].iloc[-1]).to_pydatetime(),
        "base": base,
        "scenario": scenario,
        "delta_pm25_t1": round(scenario["predicted_pm25_t1"] - base["predicted_pm25_t1"], 2),
        "changed": sorted(values),
    }
