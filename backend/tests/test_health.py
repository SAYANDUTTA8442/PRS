from fastapi.testclient import TestClient
from app.main import app


def test_health():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "rail-prs-api",
        "version": "0.4.0",
    }


def test_readiness_checks_database():
    response = TestClient(app).get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "ok",
        "version": "0.4.0",
    }


def test_openapi_includes_reservation_endpoints():
    response = TestClient(app).get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/runs/{run_id}/bookings" in paths
    assert "/api/v1/bookings/{pnr}" in paths
    assert "/health/ready" in paths
