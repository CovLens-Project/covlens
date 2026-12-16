from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from covlens.db.session import make_async_engine, make_async_session_factory, make_sync_engine
from db.conftest import get_test_database_url, reset_schema, upgrade


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    eng = make_sync_engine(get_test_database_url())
    reset_schema(eng)
    upgrade(eng)
    yield eng
    eng.dispose()


@pytest.fixture
async def sessions(migrated_engine: Engine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine: AsyncEngine = make_async_engine(get_test_database_url())
    yield make_async_session_factory(engine)
    await engine.dispose()
