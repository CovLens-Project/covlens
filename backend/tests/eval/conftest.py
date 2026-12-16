"""E-05 runner tests use the same migrated PostgreSQL as the search tests (TEST_DATABASE_URL)."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from covlens.db.session import make_sync_engine
from db.conftest import get_test_database_url, reset_schema, upgrade

# `eval` (the runner package) lives in backend/, which pytest does not put on sys.path.
BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    eng = make_sync_engine(get_test_database_url())
    reset_schema(eng)
    upgrade(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def clean_db(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as conn:
        conn.execute(text("TRUNCATE llm_calls, projects CASCADE"))
    return migrated_engine
