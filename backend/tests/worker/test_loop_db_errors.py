"""I-21: a DB error in a slot is logged and retried, and a lasting one stops the worker."""

import asyncio
import logging

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import JobKind
from covlens.worker.loop import Worker, WorkerDbUnavailable
from covlens.worker.queue import ClaimedJob, JobQueue
from worker.test_loop import _all, make_settings, until


def make_worker(queue: JobQueue, handler: object | None = None, **kw: float) -> Worker:
    handlers = {JobKind.DOCUMENT_INGEST: handler} if handler else None
    return Worker(
        queue,
        make_settings(),
        handlers,  # type: ignore[arg-type]
        db_retry_base_seconds=0.01,
        db_retry_max_seconds=0.02,
        **kw,  # type: ignore[arg-type]
    )


async def noop(job: ClaimedJob) -> None:
    return None


async def test_claim_error_is_logged_and_retried(
    queue: JobQueue,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    real = queue.claim_one
    failures = {"left": 3}

    async def flaky() -> ClaimedJob | None:
        if failures["left"]:
            failures["left"] -= 1
            raise ConnectionError("db restarting")
        return await real()

    monkeypatch.setattr(queue, "claim_one", flaky)
    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    worker = make_worker(queue, noop)
    with caplog.at_level(logging.ERROR, logger="covlens.worker"):
        task = asyncio.create_task(worker.run())
        await until(lambda: _all(sessions, "done"))
        worker.stop()
        await asyncio.wait_for(task, 5)
    failed_logs = [r for r in caplog.records if r.getMessage() == "queue operation failed"]
    assert len(failed_logs) >= 3  # every slot logs each failure; none is silent


async def test_complete_error_is_retried_so_the_job_is_not_left_running(
    queue: JobQueue,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = queue.complete
    failures = {"left": 2}

    async def flaky(job: ClaimedJob) -> None:
        if failures["left"]:
            failures["left"] -= 1
            raise ConnectionError("db restarting")
        await real(job)

    monkeypatch.setattr(queue, "complete", flaky)
    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    worker = make_worker(queue, noop)
    task = asyncio.create_task(worker.run())
    await until(lambda: _all(sessions, "done"))
    worker.stop()
    await asyncio.wait_for(task, 5)
    assert failures["left"] == 0


async def test_lasting_db_failure_stops_the_worker_with_an_error(
    queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down() -> ClaimedJob | None:
        raise ConnectionError("db gone")

    monkeypatch.setattr(queue, "claim_one", down)
    worker = make_worker(queue, db_max_consecutive_failures=3)
    # No stop() call: the worker must stop by itself so the container restarts.
    with pytest.raises(WorkerDbUnavailable):
        await asyncio.wait_for(worker.run(), 10)
    assert worker.stop_event.is_set()


async def test_complete_for_a_reclaimed_job_logs_a_warning(
    queue: JobQueue,
    sessions: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    job = await queue.claim_one()
    assert job is not None
    async with sessions() as s, s.begin():
        await s.execute(text("UPDATE jobs SET status = 'queued', locked_at = NULL"))
    with caplog.at_level(logging.WARNING, logger="covlens.worker.queue"):
        await queue.complete(job)
        await queue.fail(job, "late failure")
    messages = [r.getMessage() for r in caplog.records]
    assert "complete ignored: job no longer running" in messages
    assert "fail ignored: job no longer running" in messages
