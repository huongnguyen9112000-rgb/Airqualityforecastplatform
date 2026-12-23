from fastapi.testclient import TestClient

from forecast_app.main import app


def test_guest_access_mode_is_public_and_read_only():
    client = TestClient(app)
    response = client.get("/api/v1/access")
    assert response.status_code == 200
    assert response.json() == {
        "mode": "guest",
        "login_required": False,
        "admin_required_for_ingestion": True,
    }


def test_guest_can_read_dashboard_status_and_station_list():
    client = TestClient(app)
    assert client.get("/api/v1/status").status_code == 200
    assert client.get("/stations").status_code == 200
