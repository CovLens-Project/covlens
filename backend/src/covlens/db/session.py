"""Engine and session factories. Nothing is created at import time."""

from typing import TYPE_CHECKING

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from covlens.settings import get_settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


def _url(database_url: str | None) -> str:
    return database_url or get_settings().database_url


def make_async_engine(database_url: str | None = None) -> "AsyncEngine":
    # Imported lazily: SQLAlchemy's asyncio layer needs `greenlet`, which only the
    # api/worker processes (and their tests) need. Sync callers (alembic) must not.
    from sqlalchemy.ext.asyncio import create_async_engine

    return create_async_engine(_url(database_url), pool_pre_ping=True)


def make_async_session_factory(engine: "AsyncEngine") -> "async_sessionmaker[AsyncSession]":
    from sqlalchemy.ext.asyncio import async_sessionmaker

    # expire_on_commit=False: API/worker code reads rows after commit without lazy reloads.
    return async_sessionmaker(engine, expire_on_commit=False)


def make_sync_engine(database_url: str | None = None) -> Engine:
    """For migrations and tests (psycopg sync driver)."""
    return create_engine(_url(database_url), pool_pre_ping=True)


def make_sync_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
