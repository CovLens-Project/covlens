"""Environment-based settings. Secrets come from the environment only (never committed)."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "covlens-dev"
    s3_region: str = "ap-northeast-2"
    jwt_secret: SecretStr = SecretStr("dev-only-change-me")
    jwt_ttl_hours: int = 12
    cors_allow_origins: str = "http://localhost:3000"

    llm_backend: Literal["fake", "anthropic"] = "fake"
    anthropic_api_key: SecretStr | None = None
    llm_budget_usd_per_run: float = 2.0

    embedder: Literal["fake", "bge-m3"] = "fake"
    bge_m3_path: str | None = None
    worker_concurrency: int = 2

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
