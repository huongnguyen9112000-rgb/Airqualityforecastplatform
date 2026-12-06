# File: tests/test_state.py
from datetime import datetime, timedelta, timezone

from forecast_app.buffer import StationObservationBuffer
from forecast_app.state import ForecastTracker

TZ8 = timezone(timedelta(hours=8))
T0 = datetime(2014, 4, 1, 0, tzinfo=TZ8)


def add(buf, station, hour, pm25):
    buf.add_observation({"station": station, "source_datetime": T0 + timedelta(hours=hour), "pm25": pm25})


def test_forecast_is_scored_when_actual_arrives():
    buf, tr = StationObservationBuffer(), ForecastTracker()
    add(buf, "A", 0, 50.0)
    assert tr.record("A", T0 + timedelta(hours=1), predicted=40.0, observed_at_issue=50.0)
    assert not tr.record("A", T0 + timedelta(hours=1), 41.0, 50.0)  # trùng: bỏ qua

    assert tr.evaluate(buf) == 0  # chưa có thực tế của giờ 1
    add(buf, "A", 1, 30.0)
    assert tr.evaluate(buf) == 1

    s = tr.summary()["overall"]
    assert s["n"] == 1 and s["mae"] == 10.0 and s["bias"] == -10.0
    assert s["baseline_mae"] == 20.0  # giữ nguyên 50 thì sai 20
    # đã chấm rồi thì không ghi lại dự báo cũ
    assert not tr.record("A", T0 + timedelta(hours=1), 40.0, 50.0)


def test_missing_actual_is_dropped_after_gap():
    buf, tr = StationObservationBuffer(), ForecastTracker()
    add(buf, "A", 0, 50.0)
    tr.record("A", T0 + timedelta(hours=1), 40.0, 50.0)
    add(buf, "A", 5, 20.0)  # giờ 1 không bao giờ về
    tr.evaluate(buf)
    assert tr.summary()["pending"] == 0 and tr.summary()["overall"]["n"] == 0


def test_reset_when_session_or_cycle_changes():
    buf, tr = StationObservationBuffer(), ForecastTracker()
    tr.sync_key(("s1", 0))
    add(buf, "A", 0, 50.0)
    tr.record("A", T0 + timedelta(hours=1), 40.0, 50.0)
    add(buf, "A", 1, 30.0)
    tr.evaluate(buf)
    assert tr.summary()["overall"]["n"] == 1
    tr.sync_key(("s1", 0))  # cùng key: giữ nguyên
    assert tr.summary()["overall"]["n"] == 1
    tr.sync_key(("s1", 1))  # cycle mới
    assert tr.summary()["overall"]["n"] == 0


def test_recent_sorted_and_limited():
    buf, tr = StationObservationBuffer(), ForecastTracker()
    for h in range(0, 6):
        add(buf, "A", h, 50.0 + h)
        tr.record("A", T0 + timedelta(hours=h + 1), 45.0, 50.0)
    add(buf, "A", 6, 60.0)
    tr.evaluate(buf)
    rows = tr.recent("A", limit=3)
    assert len(rows) == 3
    assert [r["forecast_time"] for r in rows] == sorted(r["forecast_time"] for r in rows)
