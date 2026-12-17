"""Environment-based settings. Secrets come from the environment only (never committed)."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-change-me"  # noqa: S105 - public development placeholder


def _has_value(secret: SecretStr | None) -> bool:
    return secret is not None and bool(secret.get_secret_value())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: Literal["local", "test", "prod"] = "local"
    database_url: str = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "covlens-dev"
    s3_region: str = "ap-northeast-2"
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_ttl_hours: int = 12
    cors_allow_origins: str = "http://localhost:3000"

    llm_backend: Literal["fake", "anthropic"] = "fake"
    anthropic_api_key: SecretStr | None = None
    llm_budget_usd_per_run: float = 2.0

    embedder: Literal["fake", "bge-m3"] = "fake"
    bge_m3_path: str | None = None
    worker_concurrency: int = 2
    market_fetch_enabled: bool = True
    elexon_base_url: str = "https://data.elexon.co.uk/bmrs/api/v1"
    elexon_timeout_seconds: float = 30.0
    elexon_retry_backoff_seconds: float = 0.5
    worker_poll_interval_seconds: float = 1.0
    worker_stale_lock_seconds: float = 900.0
    worker_heartbeat_seconds: float = 300.0  # 1/3 of the stale time: survives two missed beats
    worker_reclaim_interval_seconds: float = 60.0
    worker_shutdown_grace_seconds: float = 30.0

    @model_validator(mode="after")
    def _check_required(self) -> "Settings":
        # Collect every problem so one failed start shows the whole fix list.
        problems: list[str] = []
        if self.app_env == "prod":
            if self.jwt_secret.get_secret_value() == DEV_JWT_SECRET:
                problems.append("JWT_SECRET (must not be the development default)")
            for name in ("database_url", "s3_bucket"):
                if name not in self.model_fields_set or not getattr(self, name):
                    problems.append(f"{name.upper()} (must be set explicitly in prod)")
            if "*" in self.cors_origins:
                problems.append("CORS_ALLOW_ORIGINS (must not contain '*')")
        if self.llm_backend == "anthropic" and not _has_value(self.anthropic_api_key):
            problems.append("ANTHROPIC_API_KEY (required when LLM_BACKEND=anthropic)")
        # Prod must never fall back to the fake embedder: its vectors make search wrong
        # without any visible failure (B-04).
        if not self.bge_m3_path and (self.app_env == "prod" or self.embedder == "bge-m3"):
            problems.append("BGE_M3_PATH (required in prod or when EMBEDDER=bge-m3)")
        if not 0 < self.worker_heartbeat_seconds < self.worker_stale_lock_seconds:
            problems.append(
                "WORKER_HEARTBEAT_SECONDS (must be > 0 and below WORKER_STALE_LOCK_SECONDS)"
            )
        if problems:
            raise ValueError("Invalid settings: " + "; ".join(problems))
        return self

    def secret_values(self) -> list[str]:
        """Secret strings the log filter must scrub."""
        candidates = (self.jwt_secret, self.anthropic_api_key)
        return [c.get_secret_value() for c in candidates if c is not None and _has_value(c)]

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
