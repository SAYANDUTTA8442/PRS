from fastapi.testclient import TestClient

from app.main import app


def test_health():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "rail-prs-api",
        "version": "0.9.6.2",
    }


def test_readiness_checks_database_and_rate_limiter():
    response = TestClient(app).get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "ok",
        "rate_limiter": "ok",
        "version": "0.9.6.2",
    }
