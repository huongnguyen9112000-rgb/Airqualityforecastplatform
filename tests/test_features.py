# File: tests/test_features.py
"""Feature parity: đặc trưng realtime phải giống hệt đặc trưng lúc train."""
import numpy as np
import pandas as pd

from forecast_app.feature_builder import build_latest_feature_row
from training.prepare_training_data import build_station_features

DROP = {"source_datetime", "station", "wd", "pm25_target"}


def synthetic_station(hours: int = 80) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    idx = pd.date_range("2013-03-01", periods=hours, freq="1h")
    df = pd.DataFrame(
        {
            "station": "Dongsi",
            "source_datetime": idx,
            "pm25": rng.uniform(10, 200, hours),
            "pm10": rng.uniform(20, 250, hours),
            "so2": rng.uniform(1, 30, hours),
            "no2": rng.uniform(5, 100, hours),
            "co": rng.uniform(300, 2000, hours),
            "o3": rng.uniform(1, 80, hours),
            "temperature": rng.uniform(-5, 30, hours),
            "pressure": rng.uniform(990, 1030, hours),
            "dew_point": rng.uniform(-15, 20, hours),
            "rain": rng.uniform(0, 2, hours),
            "wind_speed": rng.uniform(0, 5, hours),
        }
    )
    df.loc[10, "co"] = np.nan  # có dữ liệu thiếu thật
    df.loc[40, "pm25"] = np.nan
    return df


def training_columns(df: pd.DataFrame) -> list[str]:
    feats = build_station_features(df)
    return [c for c in feats.columns if c not in DROP and pd.api.types.is_numeric_dtype(feats[c])]


def test_weather_features_are_present_in_training():
    cols = training_columns(synthetic_station())
    for name in ["temperature_t", "pressure_t", "dew_point_t", "wind_speed_t", "rain_t"]:
        assert name in cols, f"thiếu {name}: WEATHER_COLS của training sai tên cột?"


def test_serving_row_equals_training_row():
    full = synthetic_station()
    train_feats = build_station_features(full)
    cols = training_columns(full)

    # Lấy 1 giờ giữa chuỗi; realtime chỉ được thấy dữ liệu tới giờ đó.
    t = pd.Timestamp("2013-03-03 12:00:00")
    expected = train_feats[train_feats["source_datetime"] == t][cols].iloc[0]
    seen = full[full["source_datetime"] <= t]
    got = build_latest_feature_row(seen, cols).iloc[0]

    pd.testing.assert_series_equal(
        got.astype(float), expected.astype(float), check_names=False, rtol=1e-9, atol=1e-9
    )


def test_no_future_leakage():
    full = synthetic_station()
    cols = training_columns(full)
    t = pd.Timestamp("2013-03-03 12:00:00")
    seen = full[full["source_datetime"] <= t].copy()
    base = build_latest_feature_row(seen, cols).iloc[0]

    # Đổi toàn bộ tương lai và PM2.5 hiện tại không được làm đổi các cột lag/rolling.
    changed = seen.copy()
    changed.loc[changed["source_datetime"] == t, "pm25"] = 9999.0
    row = build_latest_feature_row(changed, cols).iloc[0]
    lag_roll = [c for c in cols if "lag" in c or "roll" in c]
    pd.testing.assert_series_equal(base[lag_roll], row[lag_roll], check_names=False)


def test_timezone_aware_input_is_supported():
    df = synthetic_station()
    df["source_datetime"] = df["source_datetime"].dt.tz_localize("Asia/Shanghai")
    cols = training_columns(synthetic_station())
    row = build_latest_feature_row(df, cols)
    assert list(row.columns) == cols and len(row) == 1
