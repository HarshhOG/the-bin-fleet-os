from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_database_url(url: str) -> str:
    """Ensure PostgreSQL URLs (e.g. Supabase postgres:// or postgresql://) use psycopg3 driver."""
    trimmed = url.strip()
    if trimmed.startswith("postgres://"):
        return "postgresql+psycopg://" + trimmed[len("postgres://") :]
    if trimmed.startswith("postgresql://") and "+psycopg" not in trimmed:
        return "postgresql+psycopg://" + trimmed[len("postgresql://") :]
    return trimmed


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    APP_NAME: str = "THE BIN Fleet OS"
    API_V1_PREFIX: str = "/api/v1"
    DATABASE_URL: str = "sqlite:///./bin_fleet_os.db"
    JWT_SECRET_KEY: str = "change-me-in-production-bin-fleet-os-2026"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    CORS_ORIGIN_REGEX: str | None = r"https://.*\.vercel\.app"
    GPS_DISCREPANCY_KM_THRESHOLD: float = 10.0
    GPS_DISCREPANCY_PCT_THRESHOLD: float = 0.05

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _normalize_db_url(cls, v: str) -> str:
        return normalize_database_url(v)

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            raw = v.strip()
            if raw.startswith("["):
                import json

                return list(json.loads(raw))
            return [item.strip() for item in raw.split(",") if item.strip()]
        return v

    @property
    def effective_database_url(self) -> str:
        return normalize_database_url(self.DATABASE_URL)


settings = Settings()
