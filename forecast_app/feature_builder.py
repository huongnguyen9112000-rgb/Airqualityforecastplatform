# File: forecast_app/feature_builder.py
import numpy as np
import pandas as pd

POLLUTANTS = ["pm25", "pm10", "so2", "no2", "co", "o3"]
WEATHER_COLS = ["temperature", "pressure", "dew_point", "rain", "wind_speed"]
# Tên viết tắt -> tên cột đã dùng lúc train
ALIASES = {"temp": "temperature", "pres": "pressure", "dewp": "dew_point", "wspm": "wind_speed"}
WD_CATEGORIES = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def build_latest_feature_row(df_station: pd.DataFrame, feature_columns: list[str]) -> pd.DataFrame:
    """Tạo 1 dòng đặc trưng tại thời điểm mới nhất của trạm để dự báo t + 1h."""
    if df_station.empty:
        raise ValueError("Không có dữ liệu quan trắc trong buffer để tạo đặc trưng.")

    df = df_station.sort_values("source_datetime").copy()
    for short, full in ALIASES.items():
        if short in df.columns:
            df[full] = df[full].fillna(df[short]) if full in df.columns else df[short]
            df = df.drop(columns=short)
    numeric_cols = [c for c in POLLUTANTS + WEATHER_COLS if c in df.columns]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.set_index("source_datetime")
    full_idx = pd.date_range(df.index.min(), df.index.max(), freq="1h")
    df = df.reindex(full_idx)
    df.index.name = "source_datetime"
 # Giống lúc train (prepare_training_data.py): điền giá trị thiếu từ quá khứ, theo thời gian.
    if numeric_cols:
        df[numeric_cols] = df[numeric_cols].ffill()

    # Đặc trưng chu kỳ thời gian tại mốc giờ mới nhất
    hour = df.index.hour
    dayofweek = df.index.day_of_week
    month = df.index.month

    df["hour_sin"] = np.sin(2 * np.pi * hour / 24.0)
    df["hour_cos"] = np.cos(2 * np.pi * hour / 24.0)
    df["dow_sin"] = np.sin(2 * np.pi * dayofweek / 7.0)
    df["dow_cos"] = np.cos(2 * np.pi * dayofweek / 7.0)
    df["month_sin"] = np.sin(2 * np.pi * month / 12.0)
    df["month_cos"] = np.cos(2 * np.pi * month / 12.0)
    df["is_weekend"] = (dayofweek >= 5).astype(int)

    # Lag features của PM2.5
    if "pm25" in df.columns:
        for lag in [1, 2, 3, 6, 12, 24]:
            df[f"pm25_lag_{lag}"] = df["pm25"].shift(lag)

        # Rolling features trên quá khứ tới t (shift(1) tránh rò rỉ dữ liệu hiện tại)
        past_pm25 = df["pm25"].shift(1)
        for win in [3, 6, 12, 24]:
            df[f"pm25_roll_mean_{win}"] = past_pm25.rolling(win, min_periods=1).mean()
            df[f"pm25_roll_std_{win}"] = past_pm25.rolling(win, min_periods=1).std()

    # Các biến chất ô nhiễm khác và thời tiết
    for col in [c for c in POLLUTANTS if c != "pm25"] + WEATHER_COLS:
        if col in df.columns:
            df[f"{col}_t"] = df[col]
            df[f"{col}_lag_1"] = df[col].shift(1)
            df[f"{col}_lag_3"] = df[col].shift(3)

    # Hướng gió nếu có
    if "wd" in df.columns:
        wd_series = df["wd"].fillna("").astype(str).str.strip()
        cat_type = pd.CategoricalDtype(categories=WD_CATEGORIES, ordered=False)
        df["wd_code"] = wd_series.astype(cat_type).cat.codes

    latest_row = df.iloc[[-1]].copy()

    # Đảm bảo đủ mọi cột mà model đã học, thiếu cột nào thì điền NaN để SimpleImputer xử lý
    for col in feature_columns:
        if col not in latest_row.columns:
            latest_row[col] = np.nan

    return latest_row[feature_columns]
   