# File: tests/test_horizons.py
"""Test dự báo 3 giờ, 6 giờ: ghép nhãn đúng, và predictor trả thêm 'outlook'."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from forecast_app.buffer import StationObservationBuffer
from forecast_app.predictor import AirQualityPredictor
from training.train_horizons import add_horizon_target, split_by_time

TZ8 = timezone(timedelta(hours=8))


def _frame(hours=60):
    idx = pd.date_range("2016-01-01", periods=hours, freq="1h")
    df = pd.DataFrame({"station": "A", "source_datetime": idx, "pm25": np.arange(float(hours))})
    df["pm25_target"] = df["pm25"].shift(-1)
    return df.dropna(subset=["pm25_target"]).reset_index(drop=True)


def test_target_is_pm25_h_hours_ahead():
    d = add_horizon_target(_frame(), 3)
    row = d[d.source_datetime == pd.Timestamp("2016-01-01 05:00")].iloc[0]
    assert row.target_h3 == 8.0  # PM2.5 tại 08:00


def test_target_is_nan_when_future_missing():
    df = _frame().drop(index=10).reset_index(drop=True)
    d = add_horizon_target(df, 3)
    assert np.isnan(d[d.source_datetime == pd.Timestamp("2016-01-01 08:00")].iloc[0].target_h3)


def test_split_has_no_time_overlap():
    df = _frame(500)
    train, val, test = split_by_time(df)
    assert train.source_datetime.max() < val.source_datetime.min()
    assert val.source_datetime.max() < test.source_datetime.min()


class _Const:
    def __init__(self, v):
        self.v = v

    def predict(self, X):
        return np.full(len(X), self.v)


def _predictor(tmp_path, with_horizons=True):
    p = AirQualityPredictor(
        model_path=tmp_path / "m.joblib", feature_columns_path=tmp_path / "f.json", min_history=25,
    )
    p.model = _Const(50.0)
    p.feature_columns = ["pm25", "pm25_lag_1"]
    p.horizon_models = {3: _Const(80.0), 6: _Const(120.0)} if with_horizons else {}
    return p


def _buffer():
    buf = StationObservationBuffer(max_len_per_station=72)
    start = datetime(2016, 1, 1, tzinfo=TZ8)
    for i in range(30):
        buf.add_observation({"station": "A", "source_datetime": start + timedelta(hours=i), "pm25": 40.0 + i})
    return buf


def test_predict_station_returns_outlook(tmp_path):
    r = _predictor(tmp_path).predict_station("A", _buffer())
    assert r["predicted_pm25_t1"] == 50.0
    assert [o["horizon_hours"] for o in r["outlook"]] == [3, 6]
    assert r["outlook"][0]["predicted_pm25"] == 80.0
    assert r["outlook"][1]["aqi_category"] == "Unhealthy"
    delta = r["outlook"][1]["forecast_time"] - r["observation_time"]
    assert delta == timedelta(hours=6)


def test_without_extra_models_outlook_is_empty(tmp_path):
    r = _predictor(tmp_path, with_horizons=False).predict_station("A", _buffer())
    assert r["outlook"] == []
    assert r["predicted_pm25_t1"] == 50.0
