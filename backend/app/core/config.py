from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
# Anchored to this file, not the working directory: the documented location is the
# repository-root .env, while the backend is started from backend/. A later file
# wins, and real environment variables override both.
ENV_FILES = (_BACKEND_DIR.parent / ".env", _BACKEND_DIR / ".env")
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://railprs:change-me-local@localhost:5432/railprs"
    app_name: str = "RAIL-PRS API"
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    log_level: str = "INFO"
    rate_limit_redis_url: str = "redis://localhost:6379/0"
    rate_limit_admin_login_per_minute: int = 5
    rate_limit_booking_per_minute: int = 10
    rate_limit_pnr_per_minute: int = 30
    rate_limit_cancellation_per_minute: int = 10
    booking_reference_pepper: str = ""
    metrics_token: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    model_config = SettingsConfigDict(env_file=ENV_FILES, env_file_encoding="utf-8-sig", extra="ignore")

    @property
    def jwt_configured(self) -> bool:
        return len(self.jwt_secret_key.strip()) >= MIN_JWT_SECRET_LENGTH


settings = Settings()
