import hashlib
import redis
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import settings
from app.main import app
from app.rate_limiting import rate_limit_policy


def _clear_test_bucket():
    client = redis.Redis.from_url(settings.rate_limit_redis_url)
    try:
        key = "railprs:ratelimit:v1:booking-read:" + hashlib.sha256(b"testclient").hexdigest()
        client.delete(key)
    finally:
        client.close()


def test_rate_limit_policy_covers_sensitive_endpoints():
    assert rate_limit_policy("POST", "/api/v1/admin/login")[0] == "admin-login"
    assert rate_limit_policy("POST", "/api/v1/runs/123/bookings")[0] == "booking-create"
    assert rate_limit_policy("GET", "/api/v1/bookings/1234567890")[0] == "booking-read"
    assert rate_limit_policy("DELETE", "/api/v1/bookings/1234567890/passengers/7")[0] == "booking-cancel"
    assert rate_limit_policy("GET", "/health") is None


def test_pnr_endpoint_returns_429_after_configured_limit(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_pnr_per_minute", 1)
    _clear_test_bucket()
    try:
        client = TestClient(app)
        headers = {"X-Booking-Reference": "RPRS-" + "A" * 32}
        first = client.get("/api/v1/bookings/0000000000", headers=headers)
        second = client.get("/api/v1/bookings/0000000000", headers=headers)
        assert first.status_code == 404
        assert second.status_code == 429
        assert second.json()["detail"]["code"] == "RATE_LIMITED"
        assert int(second.headers["Retry-After"]) >= 1
        assert second.headers["X-RateLimit-Remaining"] == "0"
    finally:
        _clear_test_bucket()


def test_protected_endpoint_fails_closed_when_redis_is_unavailable(monkeypatch):
    class BrokenRedis:
        async def eval(self, *args, **kwargs):
            raise RedisConnectionError("redis unavailable")

    monkeypatch.setattr("app.main.get_redis_client", lambda _app: BrokenRedis())
    response = TestClient(app).get(
        "/api/v1/bookings/0000000000",
        headers={"X-Booking-Reference": "RPRS-" + "A" * 32},
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "RATE_LIMITER_UNAVAILABLE"
