from types import SimpleNamespace

from forecast_app import main


def test_readiness_exposes_warmup_and_storage_state(monkeypatch):
    monkeypatch.setattr(main, "buffer", SimpleNamespace(stats=lambda _: {
        "tracked_stations": 2,
        "total_buffered_observations": 30,
        "buffer_ready_stations": 1,
    }))
    monkeypatch.setattr(main, "predictor", SimpleNamespace(is_loaded=True, model_name="stacking-v1"))
    monkeypatch.setattr(main, "consumer", SimpleNamespace(
        connected=True, last_poll_at="2026-01-01T00:00:00Z", last_error=None
    ))
    result = main.readiness()
    assert result["status"] == "ready"
    assert result["storage"] == {"backend": "in_memory", "persistent": False}
    assert result["buffer_ready_stations"] == 1
