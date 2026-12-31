import logging
import hmac
import re
import time
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import Response, JSONResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.exceptions import RedisError

from app.api.v1.admin import router as admin_router
from app.api.v1.routes import router
from app.core.config import settings
from app.core.database import probe_engine
from app.observability import (JsonLogFormatter, request_id_context, HTTP_REQUESTS, HTTP_REQUEST_DURATION)
from app.rate_limiting import get_redis_client, rate_limit_policy, consume_rate_limit

root_logger = logging.getLogger()
if not getattr(root_logger, "_rail_prs_json_configured", False):
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root_logger.handlers[:] = [handler]
    root_logger.setLevel(settings.log_level.upper())
    root_logger._rail_prs_json_configured = True

logger = logging.getLogger("rail_prs.http")
if not settings.jwt_configured:
    # Passenger booking keeps working; administrator routes answer 503.
    logger.error("JWT_SECRET_KEY is missing or shorter than 32 characters; administrator sign-in is disabled")

app = FastAPI(
    title=settings.app_name,
    version="0.9.6.2",
    description=(
        "Academic railway passenger reservation prototype with authenticated route and schedule administration. "
        "Not an official Indian Railways service."
    ),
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
        policy = rate_limit_policy(request.method, request.url.path)
        if policy is not None:
            bucket, limit, window_seconds = policy
            try:
                redis_client = get_redis_client(request.app)
                count, ttl_ms = await consume_rate_limit(
                    redis_client, bucket, request.client.host if request.client else "unknown", window_seconds
                )
            except RedisError:
                logger.error(
                    "Rate limiter unavailable; protected request rejected",
                    extra={"event": "security.rate_limiter_unavailable", "request_id": request_id},
                )
                response = JSONResponse(
                    status_code=503,
                    content={"detail": {"code": "RATE_LIMITER_UNAVAILABLE", "message": "Protected endpoint is temporarily unavailable."}},
                )
                return response
            if count > limit:
                retry_after = max(1, (ttl_ms + 999) // 1000)
                response = JSONResponse(
                    status_code=429,
                    content={"detail": {"code": "RATE_LIMITED", "message": "Too many requests. Retry later."}},
                    headers={
                        "Retry-After": str(retry_after),
                        "X-RateLimit-Limit": str(limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )
                return response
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
        # Answer here so the response still gets CORS and request-ID headers.
        response = JSONResponse(
            status_code=500,
            content={"detail": {"code": "INTERNAL_ERROR", "message": "Internal server error."}},
        )
        return response
    finally:
        route = request.scope.get("route")
        if response is not None:
            response.headers["X-Request-ID"] = request_id
        duration = time.perf_counter() - started
        route_template = getattr(route, "path", "unmatched")
        status_code = response.status_code if response is not None else 500
        HTTP_REQUESTS.labels(request.method, route_template, str(status_code)).inc()
        HTTP_REQUEST_DURATION.labels(request.method, route_template).observe(duration)
        logger.info(
            "HTTP request completed",
            extra={
                "event": "http.request",
                "http_method": request.method,
                "http_route": route_template,
                "http_status_code": status_code,
                "duration_ms": round(duration * 1000, 2),
                "request_id": request_id,
            },
        )
        request_id_context.reset(context_token)


# Outer CORS middleware also decorates early rate-limit and dependency errors.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Idempotency-Key", "Authorization", "X-Booking-Reference", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
)

@app.get("/health", tags=["Operations"])
def health():
    return {"status": "ok", "service": "rail-prs-api", "version": "0.9.6.2"}


def _probe_database() -> None:
    with probe_engine.connect() as connection:
        connection.execute(text("SELECT 1"))


@app.get("/health/ready", tags=["Operations"])
async def readiness():
    """Readiness requires PostgreSQL and the distributed rate-limit store."""
    try:
        await run_in_threadpool(_probe_database)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    try:
        await get_redis_client(app).ping()
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Rate-limit store unavailable") from exc
    return {"status": "ready", "database": "ok", "rate_limiter": "ok", "version": "0.9.6.2"}


@app.get("/metrics", include_in_schema=False)
def metrics(authorization: str | None = Header(default=None)):
    """Prometheus scrape endpoint protected by a dedicated bearer token."""
    token = settings.metrics_token
    if len(token) < 32:
        raise HTTPException(status_code=404, detail="Not found")
    expected = f"Bearer {token}"
    if not hmac.compare_digest(authorization or "", expected):
        raise HTTPException(status_code=401, detail="Metrics authentication required")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
