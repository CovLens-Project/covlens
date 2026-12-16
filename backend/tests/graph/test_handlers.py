"""Queue payloads for run.start / run.resume reach the runner (02 §3)."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import JobKind
from covlens.graph.handlers import make_run_handlers
from covlens.worker.queue import ClaimedJob
from graph.conftest import RunnerFactory


def job(kind: JobKind, run_id: uuid.UUID, payload: dict[str, object]) -> ClaimedJob:
    return ClaimedJob(id=uuid.uuid4(), kind=kind.value, run_id=run_id, payload=payload, attempts=1)


async def test_start_and_resume_handlers(
    new_runner: RunnerFactory, sessions: async_sessionmaker[AsyncSession], run_id: uuid.UUID
) -> None:
    async with new_runner() as runner:
        handlers = make_run_handlers(runner)
        await handlers[JobKind.RUN_START](job(JobKind.RUN_START, run_id, {"run_id": str(run_id)}))
        resume = {
            "run_id": str(run_id),
            "route": "approve",
            "decision_ids": [str(uuid.uuid4())],
            "reviewer_id": str(uuid.uuid4()),
        }
        await handlers[JobKind.RUN_RESUME](job(JobKind.RUN_RESUME, run_id, resume))

    async with sessions() as s:
        status = (
            await s.execute(text("SELECT status FROM runs WHERE id = :r"), {"r": run_id})
        ).scalar_one()
    assert status == "waiting_publish"
