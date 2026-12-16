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
from covlens.graph.deps import NodeDeps
from covlens.graph.nodes import PREP_KEYS, NodeFn
from covlens.graph.runner import GraphRunner, open_runner
from covlens.graph.state import PrepResult, RunState
from covlens.llm.calllog import InMemoryCallLog
from covlens.llm.fake import FakeBackend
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
        # Own project: intake takes the project's latest documents, so a shared code would pull
        # in the model files other tests left behind and the run would get rules from them.
        project = conn.execute(
            text(
                "INSERT INTO projects (code, name, language, config_key) "
                "VALUES (:c, 'MOCK_p', 'en', 'vl') RETURNING id"
            ),
            {"c": f"T{tag}"},
        ).scalar_one()
        # One project only allows one active run per period, so give each run its own.
        start = dt.date(2000, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 100_000)
        return conn.execute(  # type: ignore[no-any-return]
            text(
                "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                "reference_date, status, missing, requested_by) VALUES "
                "(:p, :n, :s, :e, 'UTC', :e, 'queued', '{}', :u) RETURNING id"
            ),
            {
                "p": project,
                "n": f"R-{tag}",
                "s": start,
                "e": start + dt.timedelta(days=89),
                "u": user,
            },
        ).scalar_one()


async def _empty_prep(key: str, state: RunState) -> dict[str, Any]:
    result: PrepResult = {"status": "ok", "reason": None, "work": 0, "reuse": 0}
    return {"prep": {key: result}}


def _stub(key: str) -> NodeFn:
    async def node(state: RunState) -> dict[str, Any]:
        return await _empty_prep(key, state)

    return node


# Graph-level tests that are not about the prep branches run them as empty branches: the real
# ones need S3 and an embedder, and are tested in test_prep.py.
EMPTY_PREP: dict[str, NodeFn] = {node: _stub(key) for node, key in PREP_KEYS.items()}


class MemoryStorage:
    """The two S3Storage calls the publish node makes, kept in a dict (no network)."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    def read_bytes(self, key: str) -> bytes:
        return self.objects[key][0]


def default_deps() -> NodeDeps:
    """Fake LLM, in-memory call log and storage: enough for draft and publish to run."""
    return NodeDeps(
        storage=MemoryStorage(),  # type: ignore[arg-type]
        call_log=InMemoryCallLog(),
        llm_backend=FakeBackend(),
    )


RunnerFactory = Callable[..., AbstractAsyncContextManager[GraphRunner]]


@pytest.fixture
def new_runner(migrated_engine: Engine) -> RunnerFactory:
    """Each call builds a new engine, saver and graph object, as a restarted worker would."""

    @asynccontextmanager
    async def factory(
        *,
        needs_review: Callable[[Any], bool] | None = None,
        node_overrides: dict[str, NodeFn] | None = None,
        deps: NodeDeps | None = None,
    ) -> AsyncIterator[GraphRunner]:
        url = get_test_database_url()
        engine = make_async_engine(url)
        try:
            kwargs: dict[str, Any] = {
                "database_url": url,
                "prep_retry_interval": 0.01,
                "deps": deps or default_deps(),
            }
            if needs_review is not None:
                kwargs["needs_review"] = needs_review
            async with open_runner(
                make_async_session_factory(engine),
                node_overrides={**EMPTY_PREP, **(node_overrides or {})},
                **kwargs,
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
