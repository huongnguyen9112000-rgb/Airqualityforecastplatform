# File: tests/test_scenario.py
"""Test mô phỏng kịch bản: kiểm tra giá trị đầu vào và việc đổi giá trị có đi vào mô hình."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from forecast_app.buffer import StationObservationBuffer
from forecast_app.predictor import AirQualityPredictor, WarmingUpError
from forecast_app.scenario import clean_values, current_values, run_scenario

TZ8 = timezone(timedelta(hours=8))


class EchoNO2:
    """Mô hình giả: dự báo bằng đúng giá trị no2 hiện tại, để thấy việc đổi no2 có tác dụng."""

    def predict(self, X):
        return X["no2"].to_numpy(dtype=float)


def _setup(tmp_path, hours=30, short_names=False):
    p = AirQualityPredictor(model_path=tmp_path / "m", feature_columns_path=tmp_path / "f", min_history=25)
    p.model = EchoNO2()
    p.feature_columns = ["pm25", "no2", "no2_lag_1"]
    buf = StationObservationBuffer(max_len_per_station=72)
    start = datetime(2016, 1, 1, tzinfo=TZ8)
    for i in range(hours):
        obs = {"station": "A", "source_datetime": start + timedelta(hours=i), "pm25": 50.0, "no2": 20.0}
        obs["temp" if short_names else "temperature"] = 5.0
        buf.add_observation(obs)
    return p, buf


def test_changing_no2_changes_forecast(tmp_path):
    p, buf = _setup(tmp_path)
    r = run_scenario(p, buf, "A", {"no2": 60.0})
    assert r["base"]["predicted_pm25_t1"] == 20.0
    assert r["scenario"]["predicted_pm25_t1"] == 60.0
    assert r["delta_pm25_t1"] == 40.0
    assert r["changed"] == ["no2"]


def test_original_buffer_is_not_modified(tmp_path):
    p, buf = _setup(tmp_path)
    run_scenario(p, buf, "A", {"no2": 99.0})
    assert buf.get_station_dataframe("A")["no2"].iloc[-1] == 20.0


def test_current_values_reads_short_names(tmp_path):
    _, buf = _setup(tmp_path, short_names=True)
    cur = current_values(buf, "A")
    assert cur["values"]["temperature"] == 5.0
    assert cur["values"]["no2"] == 20.0
    assert cur["values"]["wind_speed"] is None


def test_warming_up_raises(tmp_path):
    p, buf = _setup(tmp_path, hours=10)
    with pytest.raises(WarmingUpError):
        run_scenario(p, buf, "A", {"no2": 30.0})


def test_unknown_station_raises(tmp_path):
    p, buf = _setup(tmp_path)
    with pytest.raises(KeyError):
        run_scenario(p, buf, "Z", {"no2": 30.0})


@pytest.mark.parametrize("bad", [{}, {"foo": 1}, {"no2": "abc"}, {"no2": float("nan")}, {"no2": 9999}, {"temperature": -90}])
def test_clean_values_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        clean_values(bad)


def test_clean_values_accepts_good_input():
    assert clean_values({"no2": "30", "temperature": -3.5}) == {"no2": 30.0, "temperature": -3.5}
