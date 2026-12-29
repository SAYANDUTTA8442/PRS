"""Redis-backed per-IP rate limiting for sensitive passenger and admin endpoints."""
import asyncio
import hashlib
from weakref import WeakKeyDictionary

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.core.config import settings

_WINDOW_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
  redis.call('PEXPIRE', KEYS[1], ARGV[1])
end
local ttl = redis.call('PTTL', KEYS[1])
return {count, ttl}
"""


def rate_limit_policy(method: str, path: str) -> tuple[str, int, int] | None:
    if method == "POST" and path == "/api/v1/admin/login":
        return "admin-login", settings.rate_limit_admin_login_per_minute, 60
    if method == "POST" and path.startswith("/api/v1/runs/") and path.endswith("/bookings"):
        return "booking-create", settings.rate_limit_booking_per_minute, 60
    if method == "GET" and (path == "/api/v1/passenger/bookings" or
                            (path.startswith("/api/v1/bookings/") and path.count("/") == 4)):
        return "booking-read", settings.rate_limit_pnr_per_minute, 60
    if method == "DELETE" and path.startswith("/api/v1/bookings/") and "/passengers/" in path:
        return "booking-cancel", settings.rate_limit_cancellation_per_minute, 60
    return None


def get_redis_client(app: FastAPI) -> Redis:
    # TestClient can create a fresh event loop per request when it is not used
    # as a context manager. Keep one async pool per event loop; production
    # workers naturally reuse one loop and therefore one shared pool.
    loop = asyncio.get_running_loop()
    clients = getattr(app.state, "rate_limit_redis_clients", None)
    if clients is None:
        clients = WeakKeyDictionary()
        app.state.rate_limit_redis_clients = clients
    client = clients.get(loop)
    if client is None:
        client = Redis.from_url(
            settings.rate_limit_redis_url,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
            health_check_interval=30,
        )
        clients[loop] = client
    return client


async def consume_rate_limit(
    client: Redis, bucket: str, client_ip: str, window_seconds: int
) -> tuple[int, int]:
    # Hash the peer address so operational Redis keys do not expose raw IP addresses.
    subject = hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
    key = f"railprs:ratelimit:v1:{bucket}:{subject}"
    count, ttl_ms = await client.eval(_WINDOW_SCRIPT, 1, key, window_seconds * 1000)
    return int(count), max(0, int(ttl_ms))
