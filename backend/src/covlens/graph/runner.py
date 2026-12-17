"""Run execution: checkpointer, `start_run`, `resume_run` (03 §2, §5.1).

`thread_id = run_id`, so any worker process that opens a runner can resume a run that
another process (or an earlier life of this one) paused.
"""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import Run
from covlens.domain.types import RunStatus
from covlens.graph.build import NeedsReview, build_graph, review_required
from covlens.graph.deps import DEPS_KEY, SESSION_FACTORY_KEY, NodeDeps
from covlens.graph.nodes import NodeFn
from covlens.graph.state import ResumePayload, RunState
from covlens.graph.steps import StepRecorder
from covlens.settings import get_settings

logger = logging.getLogger("covlens.graph")

# Where each interrupt leaves the run, by the node it stopped in.
WAITING_STATUS = {
    "human_review": RunStatus.WAITING_REVIEW,
    "publish_gate": RunStatus.WAITING_PUBLISH,
}
# Which resume route each interrupt accepts.
ACCEPTED_ROUTES = {
    "human_review": {"approve", "revise_rules", "supplement", "reject_run"},
    "publish_gate": {"publish"},
}


class InvalidResume(Exception):
    """The run is not paused where this resume value can be used."""


def checkpoint_conninfo(database_url: str) -> str:
    # The SQLAlchemy URL carries a `+psycopg` driver suffix that libpq does not know.
    return database_url.replace("+psycopg", "", 1)


class GraphRunner:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        checkpointer: AsyncPostgresSaver,
        *,
        needs_review: NeedsReview = review_required,
        node_overrides: dict[str, NodeFn] | None = None,
        prep_retry_interval: float = 0.5,
        deps: NodeDeps | None = None,
    ) -> None:
        self._sessions = sessions
        self._deps = deps or NodeDeps()
        self._recorder = StepRecorder(sessions)
        self._graph = build_graph(
            checkpointer,
            self._recorder,
            needs_review=needs_review,
            node_overrides=node_overrides,
            prep_retry_interval=prep_retry_interval,
        )

    def _config(self, run_id: uuid.UUID) -> Any:
        # Nodes read the session factory and the deps with `get_config()`.
        return {
            "configurable": {
                "thread_id": str(run_id),
                SESSION_FACTORY_KEY: self._sessions,
                DEPS_KEY: self._deps,
            }
        }

    async def _initial_state(self, run_id: uuid.UUID) -> RunState:
        async with self._sessions() as session:
            run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one()
        return {
            "run_id": str(run.id),
            "project_id": str(run.project_id),
            "reference_date": run.reference_date.isoformat(),
            "period": {
                "start": run.period_start.isoformat(),
                "end": run.period_end.isoformat(),
                "tz": run.tz,
            },
            # Placeholder until intake fixes the real input set (03 §2.3).
            "input_set_id": str(uuid.uuid4()),
            "missing": [],
            "prep": {},
            "rule_version_ids": [],
            "finding_ids": [],
            "needs_explain": False,
            "explanation_ids": [],
            "review": None,
            "draft_id": None,
            "publication_id": None,
            "warnings": [],
        }

    async def start_run(self, run_id: uuid.UUID) -> None:
        await self._drive(run_id, await self._initial_state(run_id))

    async def retry_run(self, run_id: uuid.UUID) -> None:
        """Continue a failed run from its last checkpoint; the failed node runs again.

        A run that failed before its first checkpoint has nothing to continue from and starts
        over.
        """
        if not (await self._graph.aget_state(self._config(run_id))).values:
            await self.start_run(run_id)
            return
        await self._drive(run_id, None)

    async def paused_node(self, run_id: uuid.UUID) -> str | None:
        snapshot = await self._graph.aget_state(self._config(run_id))
        return snapshot.next[0] if snapshot.next else None

    async def state_values(self, run_id: uuid.UUID) -> dict[str, Any]:
        return dict((await self._graph.aget_state(self._config(run_id))).values)

    async def resume_run(self, run_id: uuid.UUID, payload: ResumePayload) -> None:
        paused = await self.paused_node(run_id)
        if paused is not None and paused not in ACCEPTED_ROUTES:
            # The graph already took this resume value and a later node failed, so the
            # queue's retry of the same job continues from that node (I-48).
            logger.info(
                "resume already taken, continuing",
                extra={"run_id": str(run_id), "route": payload.route, "paused": paused},
            )
            await self._drive(run_id, None)
            return
        if paused is None or payload.route not in ACCEPTED_ROUTES.get(paused, set()):
            # Checked before touching the graph: a wrong resume must not fail the run.
            raise InvalidResume(f"run {run_id} paused at {paused!r} cannot take {payload.route!r}")
        await self._drive(run_id, Command(resume=payload.model_dump(mode="json")))

    async def mark_waiting_supplement(self, run_id: uuid.UUID) -> None:
        """For the API when a supplement is requested: no resume job is queued until the
        material is registered (03 §2.3)."""
        await self._recorder.set_run(str(run_id), RunStatus.WAITING_SUPPLEMENT)

    async def _drive(self, run_id: uuid.UUID, graph_input: RunState | Command[Any] | None) -> None:
        config = self._config(run_id)
        try:
            await self._graph.ainvoke(graph_input, config)
            snapshot = await self._graph.aget_state(config)
        except Exception:
            await self._recorder.set_run(str(run_id), RunStatus.FAILED)
            logger.exception("run failed", extra={"run_id": str(run_id)})
            raise
        await self._recorder.set_run(str(run_id), self._settled_status(snapshot))

    @staticmethod
    def _settled_status(snapshot: Any) -> RunStatus:
        if snapshot.next:
            return WAITING_STATUS[snapshot.next[0]]
        values = snapshot.values
        if values.get("publication_id"):
            return RunStatus.PUBLISHED
        if (values.get("review") or {}).get("route") == "reject_run":
            return RunStatus.REJECTED
        raise RuntimeError("graph ended without publishing or rejecting")


@asynccontextmanager
async def open_runner(
    sessions: async_sessionmaker[AsyncSession],
    *,
    database_url: str | None = None,
    needs_review: NeedsReview = review_required,
    node_overrides: dict[str, NodeFn] | None = None,
    prep_retry_interval: float = 0.5,
    deps: NodeDeps | None = None,
) -> AsyncIterator[GraphRunner]:
    conninfo = checkpoint_conninfo(database_url or get_settings().database_url)
    # A pool, not one connection: a dropped connection is replaced instead of killing
    # the worker. The saver wants autocommit, dict rows and no prepared statements.
    pool = AsyncConnectionPool(
        conninfo,
        min_size=1,
        max_size=4,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await pool.open()
    try:
        saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]
        # The checkpoint tables belong to langgraph and carry their own migration
        # versions, so they are created by `setup()` and kept out of Alembic
        # (migrations/env.py excludes them from autogenerate).
        await saver.setup()
        yield GraphRunner(
            sessions,
            saver,
            needs_review=needs_review,
            node_overrides=node_overrides,
            prep_retry_interval=prep_retry_interval,
            deps=deps,
        )
    finally:
        await pool.close()
