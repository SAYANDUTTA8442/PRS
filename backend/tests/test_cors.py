from fastapi.testclient import TestClient

from app.main import app


def test_passenger_booking_reference_header_is_allowed_by_cors():
    client = TestClient(app)
    response = client.options(
        "/api/v1/passenger/bookings",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-booking-reference",
        },
    )

    assert response.status_code == 200, response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "x-booking-reference" in allowed_headers
