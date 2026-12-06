# File: tests/test_consumer.py
"""Test consumer với simulator giả (không cần mạng, không cần httpx)."""
import asyncio
from datetime import datetime, timedelta, timezone

from forecast_app.buffer import StationObservationBuffer
from forecast_app.consumer import ObservationConsumer

STATIONS = ["Aotizhongxin", "Changping", "Dingling"]
TZ8 = timezone(timedelta(hours=8))
START = datetime(2013, 3, 1, tzinfo=TZ8)


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSimulator:
    """Mô phỏng /live và /live/events của Dự án 3-0 (giữ tối đa `retain` sự kiện gần nhất)."""

    def __init__(self, current_sequence=100, retain=500, session_id="sess-A", cycle=0):
        self.session_id = session_id
        self.current_sequence = current_sequence
        self.retain = retain
        self.cycle = cycle
        self.calls: list[tuple[str, dict]] = []

    def _event(self, seq):
        dt = START + timedelta(hours=seq)
        return {
            "event_type": "air_quality.observation",
            "session_id": self.session_id,
            "sequence": seq,
            "source_datetime": dt.isoformat(),
            "cycle": self.cycle,
            "observations": [
                {"station": s, "pm25": 50.0 + seq % 7, "pm10": 80.0, "co": None, "wind_direction": "N"}
                for s in STATIONS
            ],
        }

    async def get(self, url, params=None):
        params = params or {}
        path = url.split("/api/v1", 1)[1]
        self.calls.append((path, dict(params)))
        if path == "/live":
            return FakeResponse(200, {"session_id": self.session_id, "current_sequence": self.current_sequence})
        if path == "/live/events":
            oldest = max(0, self.current_sequence - self.retain + 1)
            after, limit = params["after_sequence"], params["limit"]
            if after < oldest - 1:
                return FakeResponse(410, {"detail": {"message": "gone", "oldest_available_sequence": oldest}})
            seqs = [q for q in range(after + 1, self.current_sequence + 1)][:limit]
            return FakeResponse(
                200,
                {"session_id": self.session_id, "after_sequence": after, "count": len(seqs),
                 "events": [self._event(q) for q in seqs]},
            )
        return FakeResponse(404, {})


def make(sim, **kw):
    buf = StationObservationBuffer(max_len_per_station=72)
    cons = ObservationConsumer("http://x", buf, client=sim, backfill_events=kw.pop("backfill_events", 30), **kw)
    return buf, cons


def run(coro):
    return asyncio.run(coro)


def test_initial_backfill_attaches_source_datetime():
    sim = FakeSimulator(current_sequence=100)
    buf, cons = make(sim)
    n = run(cons.poll_once())
    assert cons.last_error is None and cons.connected
    assert n == 30 * len(STATIONS)  # after = 100-30 -> sequences 71..100
    df = buf.get_station_dataframe("Changping")
    assert len(df) == 30
    assert df["source_datetime"].is_monotonic_increasing
    assert cons.session_id == "sess-A" and cons.last_sequence == 100


def test_new_events_are_not_missed_and_not_duplicated():
    sim = FakeSimulator(current_sequence=100)
    buf, cons = make(sim)
    run(cons.poll_once())
    sim.current_sequence = 105  # 5 giờ mới trong lúc chờ: phải lấy đủ cả 5
    n = run(cons.poll_once())
    assert n == 5 * len(STATIONS)
    assert buf.count("Dingling") == 35
    assert run(cons.poll_once()) == 0  # không có gì mới, không trùng
    assert buf.count("Dingling") == 35


def test_410_falls_back_to_oldest_available():
    sim = FakeSimulator(current_sequence=3123, retain=3)  # server chỉ còn 3121..3123
    buf, cons = make(sim, backfill_events=72)
    run(cons.poll_once())
    assert cons.last_error is None
    assert cons.last_sequence == 3123
    assert buf.count("Aotizhongxin") == 3
    assert any(c[0] == "/live/events" and c[1]["after_sequence"] == 3120 for c in sim.calls)


def test_new_session_resets_buffer():
    sim = FakeSimulator(current_sequence=100)
    buf, cons = make(sim)
    run(cons.poll_once())
    sim.session_id, sim.current_sequence = "sess-B", 10
    run(cons.poll_once())
    assert cons.session_id == "sess-B"
    assert cons.last_sequence == 10
    # chỉ còn dữ liệu của session mới: sequence 0..10 (11 giờ)
    assert buf.count("Changping") == 11


def test_new_cycle_clears_old_replay_data():
    sim = FakeSimulator(current_sequence=100)
    buf, cons = make(sim)
    run(cons.poll_once())
    sim.cycle, sim.current_sequence = 1, 101  # replay quay lại đầu: thời gian nhảy ngược
    # sự kiện 101 mang cycle=1 nhưng có source_datetime của chu kỳ mới
    sim._event_orig = sim._event
    sim._event = lambda seq: {**sim._event_orig(0), "sequence": seq, "cycle": 1}
    run(cons.poll_once())
    assert buf.count("Changping") == 1


def test_error_is_reported_not_silent():
    class Broken:
        async def get(self, url, params=None):
            raise ConnectionError("boom")

    buf = StationObservationBuffer()
    cons = ObservationConsumer("http://x", buf, client=Broken())
    assert run(cons.poll_once()) == 0
    assert not cons.connected and "boom" in cons.last_error
