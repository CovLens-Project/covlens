"""Node dependencies that are not state: S3, embedder, LLM backend, market fetcher.

The runner puts one `NodeDeps` into `config["configurable"]`, next to the session factory,
and nodes read it with `get_deps()`. A runner built without deps gets an empty one, so
nodes with nothing to do (no inputs of their role) still run.
"""

import datetime as dt
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langgraph.config import get_config
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.ingest.pipeline import PipelineDeps

SESSION_FACTORY_KEY = "session_factory"
DEPS_KEY = "node_deps"

# (run_id, indicator, first day, last day) -> anything that identifies the snapshot. Both days
# are included, UTC (B-08). None in `NodeDeps` means no price source is configured.
MarketFetcher = Callable[[uuid.UUID, str, dt.date, dt.date], Awaitable[Any]]


@dataclass
class NodeDeps(PipelineDeps):
    market_fetcher: MarketFetcher | None = None


def get_deps() -> NodeDeps:
    return get_config()["configurable"].get(DEPS_KEY) or NodeDeps()


def get_sessions() -> async_sessionmaker[AsyncSession]:
    sessions: async_sessionmaker[AsyncSession] = get_config()["configurable"][SESSION_FACTORY_KEY]
    return sessions
