# File: training/prepare_training_data.py
from pathlib import Path
import numpy as np
import pandas as pd

IN_FILE = Path("data/observations.parquet")
OUT_FILE = Path("data/training_features.parquet")

POLLUTANTS = ["pm25", "pm10", "so2", "no2", "co", "o3"]
# Phải trùng tên cột của build_observations_parquet.py và forecast_app/feature_builder.py
WEATHER_COLS = ["temperature", "pressure", "dew_point", "rain", "wind_speed"]
NUMERIC_COLS = POLLUTANTS + WEATHER_COLS


def build_station_features(df_station: pd.DataFrame) -> pd.DataFrame:
    df = df_station.sort_values("source_datetime").copy()
    df = df.set_index("source_datetime")

    full_idx = pd.date_range(df.index.min(), df.index.max(), freq="1h")
    df = df.reindex(full_idx)
    df.index.name = "source_datetime"

    station_vals = df_station["station"].dropna().unique()
    station_name = station_vals[0] if len(station_vals) > 0 else "unknown"
    df["station"] = station_name

        # Nhãn dự báo PM2.5 ở giờ tiếp theo (t + 1), lấy từ giá trị GỐC (chưa điền thiếu)
    # để không huấn luyện trên nhãn do ffill tự tạo ra.
    df["pm25_target"] = df["pm25"].shift(-1)

    # Điền giá trị thiếu chỉ từ quá khứ, riêng từng trạm (giống feature_builder khi chạy realtime).
    present = [c for c in NUMERIC_COLS if c in df.columns]
    df[present] = df[present].ffill()
    hour = df.index.hour
    dayofweek = df.index.dayofweek
    month = df.index.month
    df["hour_sin"] = np.sin(2 * np.pi * hour / 24.0)
    df["hour_cos"] = np.cos(2 * np.pi * hour / 24.0)
    df["dow_sin"] = np.sin(2 * np.pi * dayofweek / 7.0)
    df["dow_cos"] = np.cos(2 * np.pi * dayofweek / 7.0)
    df["month_sin"] = np.sin(2 * np.pi * month / 12.0)
    df["month_cos"] = np.cos(2 * np.pi * month / 12.0)
    df["is_weekend"] = (dayofweek >= 5).astype(int)

    for lag in [1, 2, 3, 6, 12, 24]:
        df[f"pm25_lag_{lag}"] = df["pm25"].shift(lag)

    for win in [3, 6, 12, 24]:
        past_pm25 = df["pm25"].shift(1)
        df[f"pm25_roll_mean_{win}"] = past_pm25.rolling(win, min_periods=1).mean()
        df[f"pm25_roll_std_{win}"] = past_pm25.rolling(win, min_periods=1).std()

    for col in [c for c in POLLUTANTS if c != "pm25"] + WEATHER_COLS:
        if col in df.columns:
            df[f"{col}_t"] = df[col]
            df[f"{col}_lag_1"] = df[col].shift(1)
            df[f"{col}_lag_3"] = df[col].shift(3)

    if "wd" in df.columns:
        df["wd"] = df["wd"].astype(str).str.strip()
        df["wd_code"] = df["wd"].astype("category").cat.codes

    df = df.reset_index()
    df = df.dropna(subset=["pm25_target", "pm25"]).copy()
    return df


def main() -> None:
    if not IN_FILE.exists():
        raise FileNotFoundError(f"Không tìm thấy {IN_FILE}. Hãy chạy build_observations_parquet.py trước.")

    obs = pd.read_parquet(IN_FILE)
    obs["source_datetime"] = pd.to_datetime(obs["source_datetime"])

    parts = []
    for station, grp in obs.groupby("station", dropna=False):
        parts.append(build_station_features(grp))

    result = pd.concat(parts, ignore_index=True).sort_values(["source_datetime", "station"]).reset_index(drop=True)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    result.to_parquet(OUT_FILE, index=False)
    print(f"Saved {len(result):,} rows and {result.shape[1]} columns to {OUT_FILE}")


if __name__ == "__main__":
    main()