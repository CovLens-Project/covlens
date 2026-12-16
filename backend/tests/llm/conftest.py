"""Shared fixtures for LLM tests. Nothing here touches the network or a real API key."""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect
from sqlalchemy.orm import Session

from covlens.db.session import make_sync_engine
from covlens.llm import LlmContext
from covlens.llm.calllog import InMemoryCallLog
from covlens.llm.fake import FakeBackend

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"


@pytest.fixture
def fake() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def log() -> InMemoryCallLog:
    return InMemoryCallLog()


@pytest.fixture
def make_ctx(fake: FakeBackend, log: InMemoryCallLog) -> Callable[..., LlmContext]:
    def _make(**overrides: Any) -> LlmContext:
        values: dict[str, Any] = {"log": log, "backend": fake, "node": "test_node"}
        values.update(overrides)
        return LlmContext(**values)

    return _make


@pytest.fixture(scope="session")
def llm_engine() -> Iterator[Engine]:
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)
    eng = make_sync_engine(url)
    # Never drops anything: tests/db owns schema resets; this only makes sure it exists.
    if "llm_calls" not in inspect(eng).get_table_names():
        with eng.begin() as conn:
            cfg = Config(str(BACKEND_DIR / "alembic.ini"))
            cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def session_scope(llm_engine: Engine) -> Iterator[Callable[[], Any]]:
    """Session factory whose writes roll back at the end of the test."""
    with llm_engine.connect() as connection:
        outer = connection.begin()

        @contextmanager
        def scope() -> Iterator[Session]:
            with Session(connection, join_transaction_mode="create_savepoint") as session:
                yield session
                session.commit()

        try:
            yield scope
        finally:
            outer.rollback()
