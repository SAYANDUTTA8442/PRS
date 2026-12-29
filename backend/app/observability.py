import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

request_id_context: ContextVar[str] = ContextVar("rail_prs_request_id", default="-")

# Low-cardinality labels only: never add PNRs, booking references, IPs or user data.
from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter(
    "rail_prs_http_requests_total",
    "Total HTTP requests handled by the RAIL-PRS API.",
    ("method", "route", "status"),
)
HTTP_REQUEST_DURATION = Histogram(
    "rail_prs_http_request_duration_seconds",
    "HTTP request duration in seconds.",
    ("method", "route"),
)


class JsonLogFormatter(logging.Formatter):
    """Compact JSON formatter for application logs; never serializes arbitrary record attributes."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", request_id_context.get()),
        }
        for field in ("event", "http_method", "http_route", "http_status_code", "duration_ms", "exception_type"):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info and record.exc_info[0] is not None:
            # Exception messages and tracebacks may embed SQL parameters or
            # passenger data. Keep only the exception class in structured logs.
            payload["exception_type"] = record.exc_info[0].__name__
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
