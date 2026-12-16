"""Worker tests use a real PostgreSQL (SKIP LOCKED cannot be faked)."""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from covlens.db.session import make_async_engine, make_async_session_factory, make_sync_engine
from covlens.worker.queue import JobQueue
from db.conftest import get_test_database_url, reset_schema, upgrade


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    eng = make_sync_engine(get_test_database_url())
    reset_schema(eng)
    upgrade(eng)
    yield eng
    eng.dispose()


@pytest.fixture
async def async_engine(migrated_engine: Engine) -> AsyncIterator[AsyncEngine]:
    with migrated_engine.begin() as conn:
        conn.execute(text("TRUNCATE jobs"))
    engine = make_async_engine(get_test_database_url())
    yield engine
    await engine.dispose()


@pytest.fixture
def sessions(async_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return make_async_session_factory(async_engine)


@pytest.fixture
def queue(sessions: async_sessionmaker[AsyncSession]) -> JobQueue:
    return JobQueue(sessions)
