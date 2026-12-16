"""Graph tests: real PostgreSQL for `runs`, `run_steps` and the checkpoint tables."""

import datetime as dt
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.session import make_async_engine, make_async_session_factory, make_sync_engine
from covlens.graph.nodes import NodeFn
from covlens.graph.runner import GraphRunner, open_runner
from db.conftest import get_test_database_url, reset_schema, upgrade


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    eng = make_sync_engine(get_test_database_url())
    reset_schema(eng)
    upgrade(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def run_id(migrated_engine: Engine) -> uuid.UUID:
    """A fresh `runs` row (own period, so the active-run unique index never trips)."""
    tag = uuid.uuid4().hex[:8]
    with migrated_engine.begin() as conn:
        user = conn.execute(
            text(
                "INSERT INTO users (email, password_hash, role, display_name) "
                "VALUES (:e, 'h', 'operator', 'u') RETURNING id"
            ),
            {"e": f"{tag}@x.test"},
        ).scalar_one()
        project = conn.execute(
            text(
                "INSERT INTO projects (code, name, language, config_key) "
                "VALUES ('VL', 'MOCK_p', 'en', 'vl') "
                "ON CONFLICT (code) DO UPDATE SET name = projects.name RETURNING id"
            )
        ).scalar_one()
        # One project only allows one active run per period, so give each run its own.
        start = dt.date(2000, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 100_000)
        return conn.execute(  # type: ignore[no-any-return]
            text(
                "INSERT INTO runs (project_id, run_no, mode, period_start, period_end, tz, "
                "reference_date, status, missing, requested_by) VALUES "
                "(:p, :n, 'mock', :s, :e, 'UTC', :e, 'queued', '{}', :u) RETURNING id"
            ),
            {
                "p": project,
                "n": f"R-{tag}",
                "s": start,
                "e": start + dt.timedelta(days=89),
                "u": user,
            },
        ).scalar_one()


RunnerFactory = Callable[..., AbstractAsyncContextManager[GraphRunner]]


@pytest.fixture
def new_runner(migrated_engine: Engine) -> RunnerFactory:
    """Each call builds a new engine, saver and graph object, as a restarted worker would."""

    @asynccontextmanager
    async def factory(
        *,
        needs_review: Callable[[Any], bool] | None = None,
        node_overrides: dict[str, NodeFn] | None = None,
    ) -> AsyncIterator[GraphRunner]:
        url = get_test_database_url()
        engine = make_async_engine(url)
        try:
            kwargs: dict[str, Any] = {"database_url": url, "prep_retry_interval": 0.01}
            if needs_review is not None:
                kwargs["needs_review"] = needs_review
            async with open_runner(
                make_async_session_factory(engine), node_overrides=node_overrides, **kwargs
            ) as runner:
                yield runner
        finally:
            await engine.dispose()

    return factory


@pytest.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = make_async_engine(get_test_database_url())
    yield make_async_session_factory(engine)
    await engine.dispose()
