from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.core.database import engine
from app.api.v1.routes import router
from app.api.v1.admin import router as admin_router
from app.core.config import settings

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
    allow_headers=["Content-Type", "Idempotency-Key", "Authorization", "X-Booking-Reference"],
)
app.include_router(router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")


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
