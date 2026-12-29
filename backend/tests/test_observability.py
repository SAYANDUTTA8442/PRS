import json
import logging

from fastapi.testclient import TestClient

from app.main import app
from app.observability import JsonLogFormatter


def test_request_logs_are_structured_and_return_a_request_id(caplog):
    caplog.set_level(logging.INFO, logger="rail_prs.http")
    response = TestClient(app).get("/health", headers={"X-Request-ID": "test-trace-123"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "test-trace-123"
    record = next(item for item in caplog.records if getattr(item, "event", None) == "http.request")
    structured = json.loads(JsonLogFormatter().format(record))

    assert structured["request_id"] == "test-trace-123"
    assert structured["http_method"] == "GET"
    assert structured["http_route"] == "/health"
    assert structured["http_status_code"] == 200
    assert isinstance(structured["duration_ms"], float)


def test_request_logs_use_route_template_not_private_resource_identifier(caplog):
    caplog.set_level(logging.INFO, logger="rail_prs.http")
    private_pnr = "9876543210"
    response = TestClient(app).get(
        f"/api/v1/bookings/{private_pnr}",
        headers={"X-Booking-Reference": "RPRS-" + "A" * 32},
    )

    assert response.status_code == 404
    record = next(item for item in caplog.records if getattr(item, "event", None) == "http.request")
    assert record.http_route == "/bookings/{pnr}"
    assert private_pnr not in record.getMessage()
    assert private_pnr not in JsonLogFormatter().format(record)
