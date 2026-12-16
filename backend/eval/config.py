"""Runner settings and the guard that keeps evaluation away from the development database."""

import datetime as dt
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from covlens.eval_datasets import DATASETS_DIR

DEFAULT_BUDGET_USD = Decimal(10)  # 10 §4 and §7
RESULTS_DIR = Path(__file__).resolve().parent / "results"
MANIFEST_NAME = "eval_sources.yaml"


class EvalConfigError(Exception):
    """A setting is missing or unsafe. The run stops before touching anything."""


class EvalSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    eval_database_url: str | None = None
    sources_dir: Path | None = None
    eval_budget_usd: Decimal = DEFAULT_BUDGET_USD


class EvalConfig(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    database_url: str
    sources_dir: Path
    budget_usd: Decimal = DEFAULT_BUDGET_USD
    results_dir: Path = RESULTS_DIR
    datasets_dir: Path = DATASETS_DIR

    @property
    def manifest_path(self) -> Path:
        return self.sources_dir / MANIFEST_NAME


def require_eval_database(url: str | None, *, dev_url: str | None = None) -> str:
    """The runner recreates documents and clauses, so it must never point at a shared database.

    The database name has to contain `eval`; this is a name check on purpose, simple enough
    that a person reading the error knows what to rename.
    """
    if not url:
        raise EvalConfigError("EVAL_DATABASE_URL is not set; evaluation needs its own database")
    name = make_url(url).database or ""
    if "eval" not in name.lower():
        raise EvalConfigError(
            f"EVAL_DATABASE_URL database name {name!r} must contain 'eval' "
            "(refusing to evaluate on a database that may hold real data)"
        )
    if dev_url and make_url(dev_url).render_as_string(hide_password=True) == make_url(
        url
    ).render_as_string(hide_password=True):
        raise EvalConfigError("EVAL_DATABASE_URL must differ from DATABASE_URL")
    return url


def load_config(settings: EvalSettings | None = None, *, dev_url: str | None = None) -> EvalConfig:
    s = settings or EvalSettings()
    url = require_eval_database(s.eval_database_url, dev_url=dev_url)
    if s.sources_dir is None:
        raise EvalConfigError("SOURCES_DIR is not set; the manifest lives in that folder")
    if s.eval_budget_usd <= 0:
        raise EvalConfigError("EVAL_BUDGET_USD must be positive")
    return EvalConfig(database_url=url, sources_dir=s.sources_dir, budget_usd=s.eval_budget_usd)


def utc_stamp(now: dt.datetime) -> str:
    return now.astimezone(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
