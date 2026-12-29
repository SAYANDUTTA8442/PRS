import json
import logging
import sys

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



def test_metrics_endpoint_requires_dedicated_token(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "metrics_token", "test-metrics-token-with-at-least-32-characters")
    client = TestClient(app)
    denied = client.get("/metrics")
    assert denied.status_code == 401
    allowed = client.get(
        "/metrics",
        headers={"Authorization": "Bearer test-metrics-token-with-at-least-32-characters"},
    )
    assert allowed.status_code == 200
    assert "rail_prs_http_requests_total" in allowed.text



def test_json_formatter_omits_exception_message_and_traceback():
    try:
        raise RuntimeError("private passenger data and SQL parameters")
    except RuntimeError:
        record = logging.LogRecord(
            "test", logging.ERROR, __file__, 1, "Database operation failed", (), sys.exc_info()
        )

    formatted = JsonLogFormatter().format(record)
    structured = json.loads(formatted)

    assert structured["exception_type"] == "RuntimeError"
    assert "private passenger data" not in formatted
    assert "SQL parameters" not in formatted
    assert "exception" not in structured
