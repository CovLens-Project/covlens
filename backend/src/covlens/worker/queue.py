"""Job queue on the `jobs` table (02 §3; 04 `jobs`).

Claiming uses `FOR UPDATE SKIP LOCKED`, so concurrent workers never take the same row.
Timestamps come from the database clock (`now()`) so worker clock skew cannot matter.
"""

import logging
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import Job
from covlens.domain.types import JobKind
from covlens.logging import MaskingFilter
from covlens.settings import get_settings

logger = logging.getLogger("covlens.worker.queue")

MAX_ATTEMPTS = 3
MAX_ERROR_CHARS = 200
MAX_STORED_CHARS = 300

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"


class ClaimedJob(BaseModel):
    """Snapshot of a job at claim time. `attempts` already includes this attempt."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    kind: str
    run_id: uuid.UUID | None
    payload: Any
    attempts: int


def describe_error(error: BaseException) -> str:
    """Error type and a short, masked, single-line message. No payloads or raw text."""
    message = " ".join(str(error).split())[:MAX_ERROR_CHARS]
    masker = MaskingFilter(get_settings().secret_values())
    return masker.mask_text(f"{type(error).__name__}: {message}")


class JobQueue:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> None:
        self._sessions = session_factory
        self._max_attempts = max_attempts

    async def enqueue(
        self, kind: JobKind, payload: Any, run_id: uuid.UUID | None = None
    ) -> uuid.UUID:
        async with self._sessions() as session, session.begin():
            job = Job(kind=kind.value, payload=payload, run_id=run_id)
            session.add(job)
            await session.flush()
            return job.id

    async def claim_one(self) -> ClaimedJob | None:
        # One short transaction: the row lock is released at commit, after the status
        # is already `running`, so a second worker skips it or sees it as taken.
        async with self._sessions() as session, session.begin():
            row = (
                await session.execute(
                    select(Job)
                    .where(Job.status == QUEUED)
                    .order_by(Job.created_at, Job.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            row.status = RUNNING
            row.locked_at = func.now()
            row.attempts = row.attempts + 1
            await session.flush()
            await session.refresh(row)
            return ClaimedJob(
                id=row.id,
                kind=row.kind,
                run_id=row.run_id,
                payload=row.payload,
                attempts=row.attempts,
            )

    async def renew_lock(self, job: ClaimedJob) -> bool:
        """Push `locked_at` forward while the job is still ours. False means it was
        reclaimed (status or attempts changed), so a long handler is no longer protected."""
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(Job)
                .where(Job.id == job.id, Job.status == RUNNING, Job.attempts == job.attempts)
                .values(locked_at=func.now())
            )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def complete(self, job: ClaimedJob) -> None:
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(Job)
                .where(Job.id == job.id, Job.status == RUNNING, Job.attempts == job.attempts)
                .values(status=DONE, locked_at=None, last_error=None)
            )
        if not result.rowcount:  # type: ignore[attr-defined]
            # Reclaimed while we worked: another worker may run it again (I-21).
            logger.warning(
                "complete ignored: job no longer running",
                extra={"job_id": str(job.id), "kind": job.kind},
            )

    async def fail(self, job: ClaimedJob, error: BaseException | str) -> str:
        """Requeue while attempts remain, else mark failed. Returns the new status."""
        text = describe_error(error) if isinstance(error, BaseException) else error
        status = QUEUED if job.attempts < self._max_attempts else FAILED
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                update(Job)
                .where(Job.id == job.id, Job.status == RUNNING, Job.attempts == job.attempts)
                .values(status=status, locked_at=None, last_error=text[:MAX_STORED_CHARS])
            )
        if not result.rowcount:  # type: ignore[attr-defined]
            logger.warning(
                "fail ignored: job no longer running",
                extra={"job_id": str(job.id), "kind": job.kind},
            )
        logger.warning(
            "job failed", extra={"job_id": str(job.id), "kind": job.kind, "next_status": status}
        )
        return status

    async def reclaim_stale(self, stale_after_seconds: float) -> int:
        """Recover jobs whose worker died. Attempts are kept, so a job that keeps
        killing its worker still ends as `failed` after `max_attempts`."""
        cutoff = func.now() - func.make_interval(0, 0, 0, 0, 0, 0, stale_after_seconds)
        stale = (Job.status == RUNNING) & (Job.locked_at < cutoff)
        async with self._sessions() as session, session.begin():
            exhausted = await session.execute(
                update(Job)
                .where(stale, Job.attempts >= self._max_attempts)
                .values(status=FAILED, locked_at=None, last_error="WorkerLost: lock expired")
            )
            requeued = await session.execute(
                update(Job)
                .where(stale, Job.attempts < self._max_attempts)
                .values(status=QUEUED, locked_at=None, last_error="WorkerLost: lock expired")
            )
        total = int(exhausted.rowcount or 0) + int(requeued.rowcount or 0)  # type: ignore[attr-defined]
        if total:
            logger.warning("reclaimed stale jobs", extra={"count": total})
        return total
