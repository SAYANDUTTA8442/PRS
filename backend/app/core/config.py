from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://railprs:change-me-local@localhost:5432/railprs"
    app_name: str = "RAIL-PRS API"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
