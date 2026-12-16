"""`run_steps` and `runs` bookkeeping for the graph (04 §2.3).

Writes use their own short transactions, so a step row survives a node that rolls back
or is interrupted.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import Run, RunStep
from covlens.domain.types import RunStatus, StepStatus


class StepRecorder:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def record_step(
        self,
        *,
        run_id: str,
        input_set_id: str,
        node: str,
        stage: int,
        status: StepStatus,
        started_at: dt.datetime,
        finished: bool,
        summary: dict[str, Any] | None = None,
    ) -> None:
        # Idempotency key (run_id, input_set_id, node): a re-run overwrites (03 §1).
        values = {
            "run_id": uuid.UUID(run_id),
            "input_set_id": uuid.UUID(input_set_id),
            "node": node,
            "stage": stage,
            "status": status.value,
            "started_at": started_at,
            "ended_at": func.now() if finished else None,
            "summary": summary,
        }
        stmt = insert(RunStep).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["run_id", "input_set_id", "node"],
            set_={
                k: stmt.excluded[k]
                for k in ("stage", "status", "started_at", "ended_at", "summary")
            },
        )
        async with self._sessions() as session, session.begin():
            await session.execute(stmt)

    async def set_run(
        self,
        run_id: str,
        status: RunStatus | None = None,
        *,
        current_node: str | None = None,
        input_set_id: str | None = None,
    ) -> None:
        values: dict[str, Any] = {}
        if status is not None:
            values["status"] = status.value
        if current_node is not None:
            values["current_node"] = current_node
        if input_set_id is not None:
            values["current_input_set_id"] = uuid.UUID(input_set_id)
        if not values:
            return
        async with self._sessions() as session, session.begin():
            await session.execute(update(Run).where(Run.id == uuid.UUID(run_id)).values(**values))
