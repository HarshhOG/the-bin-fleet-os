import json
from urllib.parse import parse_qs, urlparse

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_JWT_SECRETS = frozenset(
    {
        "",
        "change-me-in-production-bin-fleet-os-2026",
        "replace-with-strong-random-secret",
        "secret",
        "changeme",
        "dev-secret",
    }
)
DEV_SEED_ENVIRONMENTS = frozenset({"development", "local", "test"})
PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
STRICT_ENVIRONMENTS = frozenset({"production", "prod", "staging", "preview"})
LOCAL_DB_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "postgres", "db"})
ALLOWED_REMOTE_SSLMODES = frozenset({"require", "verify-ca", "verify-full"})


def normalize_database_url(url: str) -> str:
    """Ensure PostgreSQL URLs (e.g. Supabase postgres:// or postgresql://) use psycopg3 driver."""
    trimmed = url.strip()
    if trimmed.startswith("postgres://"):
        return "postgresql+psycopg://" + trimmed[len("postgres://") :]
    if trimmed.startswith("postgresql://") and "+psycopg" not in trimmed:
        return "postgresql+psycopg://" + trimmed[len("postgresql://") :]
    return trimmed


def _is_localhost_origin(origin: str) -> bool:
    parsed = urlparse(origin.strip())
    return (parsed.hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    APP_NAME: str = "THE BIN Fleet OS"
    API_V1_PREFIX: str = "/api/v1"
    DATABASE_URL: str = "sqlite:///./bin_fleet_os.db"
    MIGRATION_DATABASE_URL: str | None = None
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 300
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

    @field_validator("MIGRATION_DATABASE_URL", mode="before")
    @classmethod
    def _normalize_migration_db_url(cls, v: str | None) -> str | None:
        if v is None or not str(v).strip():
            return None
        return normalize_database_url(str(v))

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return []
            if raw.startswith("["):
                return list(json.loads(raw))
            return [item.strip() for item in raw.split(",") if item.strip()]
        return v

    @property
    def normalized_app_env(self) -> str:
        return self.APP_ENV.strip().lower()

    @property
    def is_production(self) -> bool:
        return self.normalized_app_env in PRODUCTION_ENVIRONMENTS

    @property
    def is_strict_env(self) -> bool:
        return self.normalized_app_env in STRICT_ENVIRONMENTS

    @property
    def is_dev_seed_allowed(self) -> bool:
        return self.normalized_app_env in DEV_SEED_ENVIRONMENTS

    @property
    def effective_database_url(self) -> str:
        return normalize_database_url(self.DATABASE_URL)

    @property
    def effective_migration_database_url(self) -> str:
        if self.MIGRATION_DATABASE_URL:
            return normalize_database_url(self.MIGRATION_DATABASE_URL)
        return self.effective_database_url

    @staticmethod
    def _validate_postgres_url(url: str, label: str) -> None:
        if url.startswith("sqlite"):
            raise ValueError(f"{label} cannot use SQLite in production/staging environments")
        if not url.startswith("postgresql+psycopg://"):
            raise ValueError(f"{label} must use a PostgreSQL psycopg3 URL in production/staging environments")
        parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
        host = (parsed.hostname or "").lower()
        query = parse_qs(parsed.query)
        sslmodes = [m.lower() for m in query.get("sslmode", [])]
        if "disable" in sslmodes:
            raise ValueError(f"{label} cannot set sslmode=disable in production/staging environments")
        if host not in LOCAL_DB_HOSTS and not any(m in ALLOWED_REMOTE_SSLMODES for m in sslmodes):
            raise ValueError(
                f"{label} for remote host '{host}' must require SSL (sslmode=require|verify-ca|verify-full)"
            )

    def validate_production_safety(self) -> None:
        """Validate strict security configuration when running in production or staging."""
        if not self.is_strict_env:
            return

        secret = self.JWT_SECRET_KEY.strip()
        if secret.lower() in INSECURE_JWT_SECRETS or len(secret) < 32:
            raise ValueError(
                "JWT_SECRET_KEY must be a non-default secret of at least 32 characters in production/staging"
            )

        self._validate_postgres_url(self.effective_database_url, "DATABASE_URL")
        if self.MIGRATION_DATABASE_URL:
            self._validate_postgres_url(self.effective_migration_database_url, "MIGRATION_DATABASE_URL")

        if any(origin.strip() == "*" for origin in self.CORS_ORIGINS):
            raise ValueError("CORS_ORIGINS cannot include wildcard '*' when credentials are enabled")

        if self.CORS_ORIGIN_REGEX and self.CORS_ORIGIN_REGEX.strip() in {".*", ".+", "^.*$", "^.+$"}:
            raise ValueError("CORS_ORIGIN_REGEX cannot be an unrestricted catch-all pattern in production/staging")

        if self.is_production:
            if not self.CORS_ORIGINS:
                raise ValueError("CORS_ORIGINS must specify explicit allowed HTTPS frontend origins in production")
            if any(_is_localhost_origin(origin) for origin in self.CORS_ORIGINS):
                raise ValueError("CORS_ORIGINS cannot include localhost/127.0.0.1 origins in production")
            if not all(origin.strip().startswith("https://") for origin in self.CORS_ORIGINS):
                raise ValueError("CORS_ORIGINS entries must use https:// in production")

    @model_validator(mode="after")
    def _enforce_strict_env_validation(self) -> "Settings":
        self.validate_production_safety()
        return self


settings = Settings()
