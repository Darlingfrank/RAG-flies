"""Application settings, loaded from environment variables and .env.

Uses pydantic-settings. The .env file is looked up automatically by walking
upwards from this file, so the process working directory does not matter
(pydantic-settings resolves a relative env_file against the cwd).
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_env_file() -> Path | None:
    """Walk up from this file and return the first .env found, or None."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / ".env"
        if candidate.is_file():
            return candidate
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_find_env_file() or ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- application ---
    app_name: str = "rag-knowledge-base"
    log_level: str = "INFO"

    # --- postgres ---
    postgres_user: str = "rag"
    postgres_password: str = "rag"
    postgres_db: str = "rag_kb"
    postgres_port: int = 5432
    database_url: str = "postgresql+asyncpg://rag:rag@localhost:5432/rag_kb"

    # --- tencent cloud cos (object storage) ---
    # Maps to the COS_SECRET_ID / COS_SECRET_KEY / COS_REGION / COS_BUCKET
    # entries in .env.
    cos_secret_id: str = Field(default="", alias="COS_SECRET_ID")
    cos_secret_key: str = Field(default="", alias="COS_SECRET_KEY")
    cos_region: str = Field(default="ap-guangzhou", alias="COS_REGION")
    cos_bucket: str = Field(default="", alias="COS_BUCKET")

    # --- cors ---
    cors_origins: str = Field(
        default="http://localhost:5173",
        alias="CORS_ORIGINS",
    )

    @property
    def cos_configured(self) -> bool:
        """True when the three required COS values are all present."""
        return bool(self.cos_secret_id and self.cos_secret_key and self.cos_bucket)

    @property
    def cors_origins_list(self) -> list[str]:
        """Comma-separated origins as a list, blanks removed."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the single cached Settings instance."""
    return Settings()


# Module-level instance, so both styles work:
#   from app.core.config import settings       (tutorial style)
#   from app.core.config import get_settings   (function style)
settings: Settings = get_settings()
