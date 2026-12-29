from fastapi.testclient import TestClient

from app.main import app


def test_passenger_booking_reference_and_request_id_headers_are_allowed_by_cors():
    client = TestClient(app)
    preflight = client.options(
        "/api/v1/passenger/bookings",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-booking-reference, x-request-id",
        },
    )

    assert preflight.status_code == 200, preflight.text
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"
    allowed_headers = preflight.headers["access-control-allow-headers"].lower()
    assert "x-booking-reference" in allowed_headers
    assert "x-request-id" in allowed_headers

    response = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 200
    exposed_headers = response.headers.get("access-control-expose-headers", "").lower()
    assert "x-request-id" in exposed_headers
    assert "retry-after" in exposed_headers
    assert "x-ratelimit-limit" in exposed_headers
    assert "x-ratelimit-remaining" in exposed_headers
    assert response.headers.get("X-Request-ID")


def test_rate_limited_response_includes_cors_headers(monkeypatch):
    import app.main as main_module

    async def fake_consume_rate_limit(*args, **kwargs):
        return 2, 60000

    monkeypatch.setattr(main_module, "rate_limit_policy", lambda method, path: ("test", 1, 60))
    monkeypatch.setattr(main_module, "get_redis_client", lambda app: object())
    monkeypatch.setattr(main_module, "consume_rate_limit", fake_consume_rate_limit)
    response = TestClient(app).get("/health", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 429
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["retry-after"] == "60"
