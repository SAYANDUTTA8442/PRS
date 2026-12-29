import logging
import re
import time
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.admin import router as admin_router
from app.api.v1.routes import router
from app.core.config import settings
from app.core.database import engine
from app.observability import JsonLogFormatter, request_id_context

root_logger = logging.getLogger()
if not getattr(root_logger, "_rail_prs_json_configured", False):
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root_logger.handlers[:] = [handler]
    root_logger.setLevel(settings.log_level.upper())
    root_logger._rail_prs_json_configured = True

logger = logging.getLogger("rail_prs.http")

app = FastAPI(
    title=settings.app_name,
    version="0.9.0",
    description=(
        "Academic railway passenger reservation prototype with authenticated route and schedule administration. "
        "Not an official Indian Railways service."
    ),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Idempotency-Key", "Authorization", "X-Booking-Reference", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.include_router(router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")


@app.middleware("http")
async def request_observability(request: Request, call_next):
    """Emit one structured record per request without logging raw paths or payloads."""
    supplied_id = request.headers.get("X-Request-ID", "")
    request_id = supplied_id if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", supplied_id) else uuid4().hex
    context_token = request_id_context.set(request_id)
    started = time.perf_counter()
    response = None
    try:
        response = await call_next(request)
        return response
    except Exception as exc:
        route = request.scope.get("route")
        # Do not serialize exception text or request payloads: DB exceptions can contain SQL parameters.
        logger.error(
            "Unhandled request exception",
            extra={
                "event": "http.request.exception",
                "http_method": request.method,
                "http_route": getattr(route, "path", "unmatched"),
                "request_id": request_id,
                "exception_type": type(exc).__name__,
            },
        )
        raise
    finally:
        route = request.scope.get("route")
        if response is not None:
            response.headers["X-Request-ID"] = request_id
        logger.info(
            "HTTP request completed",
            extra={
                "event": "http.request",
                "http_method": request.method,
                "http_route": getattr(route, "path", "unmatched"),
                "http_status_code": response.status_code if response is not None else 500,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "request_id": request_id,
            },
        )
        request_id_context.reset(context_token)


@app.get("/health", tags=["Operations"])
def health():
    return {"status": "ok", "service": "rail-prs-api", "version": "0.9.0"}


@app.get("/health/ready", tags=["Operations"])
def readiness():
    """Readiness probe: the API is ready only when PostgreSQL accepts queries."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "ready", "database": "ok", "version": "0.9.0"}
