"""Request-scoped dependencies shared by routes."""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.session import make_async_engine, make_async_session_factory


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    # Created on first use so importing the app never opens a database connection.
    state = request.app.state
    factory: async_sessionmaker[AsyncSession] | None = getattr(state, "session_factory", None)
    if factory is None:
        factory = make_async_session_factory(make_async_engine())
        state.session_factory = factory
    return factory


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with get_session_factory(request)() as session:
        yield session
