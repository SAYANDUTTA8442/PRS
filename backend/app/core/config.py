from pydantic_settings import BaseSettings, SettingsConfigDict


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
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
