"""Running jobs renew their lock; a reclaimed job is never overwritten by its old worker."""

import asyncio
import logging
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import JobKind
from covlens.settings import Settings
from covlens.worker.loop import Worker
from covlens.worker.queue import ClaimedJob, JobQueue

from .test_loop import make_settings, statuses, until


async def _row(sessions: async_sessionmaker[AsyncSession], job_id: uuid.UUID) -> dict[str, object]:
    async with sessions() as s:
        res = await s.execute(
            text("SELECT status, attempts, locked_at FROM jobs WHERE id = :i"), {"i": job_id}
        )
        return dict(res.mappings().one())


async def _make_stale(sessions: async_sessionmaker[AsyncSession], job_id: uuid.UUID) -> None:
    async with sessions() as s, s.begin():
        await s.execute(
            text("UPDATE jobs SET locked_at = now() - interval '2 hours' WHERE id = :i"),
            {"i": job_id},
        )


async def test_long_handler_is_not_reclaimed(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async def slow(job: ClaimedJob) -> None:
        await asyncio.sleep(2.0)  # well past the stale time below

    job_id = await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    settings = make_settings(
        worker_stale_lock_seconds=0.6,
        worker_heartbeat_seconds=0.15,
        worker_reclaim_interval_seconds=0.1,
        worker_concurrency=1,
    )
    worker = Worker(queue, settings, {JobKind.DOCUMENT_INGEST: slow})
    task = asyncio.create_task(worker.run())
    await until(lambda: _done(sessions))
    worker.stop()
    await asyncio.wait_for(task, 5)
    row = await _row(sessions, job_id)
    assert row["status"] == "done" and row["attempts"] == 1


async def _done(sessions: async_sessionmaker[AsyncSession]) -> bool:
    return await statuses(sessions) == ["done"]


async def test_without_heartbeat_the_long_handler_would_be_reclaimed(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    # Guards the test above: with the same timings but a stale lock, reclaim does fire.
    job_id = await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    await queue.claim_one()
    await asyncio.sleep(0.8)
    assert await queue.reclaim_stale(0.6) == 1
    assert (await _row(sessions, job_id))["status"] == "queued"


async def test_heartbeat_stops_after_handler_ends(queue: JobQueue) -> None:
    calls = 0
    original = queue.renew_lock

    async def counting(job: ClaimedJob) -> bool:
        nonlocal calls
        calls += 1
        return await original(job)

    queue.renew_lock = counting  # type: ignore[method-assign]

    async def handler(job: ClaimedJob) -> None:
        await asyncio.sleep(0.5)

    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    job = await queue.claim_one()
    assert job is not None
    worker = Worker(
        queue,
        make_settings(worker_stale_lock_seconds=5.0, worker_heartbeat_seconds=0.1),
        {JobKind.DOCUMENT_INGEST: handler},
    )
    await worker.process(job)
    assert calls >= 2
    seen = calls
    await asyncio.sleep(0.4)
    assert calls == seen


async def test_heartbeat_stops_when_handler_raises_or_is_cancelled(queue: JobQueue) -> None:
    calls = 0

    async def counting(job: ClaimedJob) -> bool:
        nonlocal calls
        calls += 1
        return True

    queue.renew_lock = counting  # type: ignore[method-assign]
    settings = make_settings(worker_stale_lock_seconds=5.0, worker_heartbeat_seconds=0.05)

    async def boom(job: ClaimedJob) -> None:
        await asyncio.sleep(0.2)
        raise RuntimeError("boom")

    async def forever(job: ClaimedJob) -> None:
        await asyncio.sleep(60)

    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    job = await queue.claim_one()
    assert job is not None
    await Worker(queue, settings, {JobKind.DOCUMENT_INGEST: boom}).process(job)
    seen = calls
    await asyncio.sleep(0.2)
    assert calls == seen

    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    job2 = await queue.claim_one()
    assert job2 is not None
    task = asyncio.create_task(
        Worker(queue, settings, {JobKind.DOCUMENT_INGEST: forever}).process(job2)
    )
    await asyncio.sleep(0.2)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    seen = calls
    await asyncio.sleep(0.2)
    assert calls == seen


async def test_renew_failure_does_not_kill_handler(queue: JobQueue) -> None:
    async def broken(job: ClaimedJob) -> bool:
        raise ConnectionError("db down")

    queue.renew_lock = broken  # type: ignore[method-assign]
    finished = False

    async def handler(job: ClaimedJob) -> None:
        nonlocal finished
        await asyncio.sleep(0.4)
        finished = True

    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    job = await queue.claim_one()
    assert job is not None
    worker = Worker(
        queue,
        make_settings(worker_stale_lock_seconds=5.0, worker_heartbeat_seconds=0.05),
        {JobKind.DOCUMENT_INGEST: handler},
        db_retry_base_seconds=0.01,
        db_max_consecutive_failures=2,
    )
    await worker.process(job)
    assert finished


async def test_renew_lock_moves_locked_at_only_while_owned(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    job_id = await queue.enqueue(JobKind.RUN_START, {})
    job = await queue.claim_one()
    assert job is not None
    await _make_stale(sessions, job_id)
    assert await queue.renew_lock(job) is True
    assert await queue.reclaim_stale(900) == 0  # lock is fresh again
    await _make_stale(sessions, job_id)
    await queue.reclaim_stale(900)
    assert await queue.renew_lock(job) is False  # requeued: no longer ours
    again = await queue.claim_one()
    assert again is not None
    assert await queue.renew_lock(job) is False  # running again, but a newer attempt
    assert await queue.renew_lock(again) is True


async def test_lost_ownership_is_logged(queue: JobQueue, caplog: pytest.LogCaptureFixture) -> None:
    async def lost(job: ClaimedJob) -> bool:
        return False

    queue.renew_lock = lost  # type: ignore[method-assign]

    async def handler(job: ClaimedJob) -> None:
        await asyncio.sleep(0.3)

    await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    job = await queue.claim_one()
    assert job is not None
    worker = Worker(
        queue,
        make_settings(worker_stale_lock_seconds=5.0, worker_heartbeat_seconds=0.05),
        {JobKind.DOCUMENT_INGEST: handler},
    )
    with caplog.at_level(logging.WARNING, logger="covlens.worker"):
        await worker.process(job)
    assert any("lock lost" in r.message for r in caplog.records)


async def test_late_complete_and_fail_do_not_overwrite_a_new_attempt(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession], caplog: pytest.LogCaptureFixture
) -> None:
    job_id = await queue.enqueue(JobKind.RUN_START, {})
    first = await queue.claim_one()
    assert first is not None
    await _make_stale(sessions, job_id)
    assert await queue.reclaim_stale(900) == 1
    second = await queue.claim_one()  # another worker took it over
    assert second is not None and second.attempts == 2

    with caplog.at_level(logging.WARNING, logger="covlens.worker.queue"):
        await queue.complete(first)
        await queue.fail(first, RuntimeError("late"))
    row = await _row(sessions, job_id)
    assert row["status"] == "running" and row["attempts"] == 2 and row["locked_at"] is not None
    assert sum("no longer running" in r.message for r in caplog.records) == 2

    await queue.complete(second)
    assert (await _row(sessions, job_id))["status"] == "done"


def test_heartbeat_setting_must_be_below_stale_time() -> None:
    default = Settings(_env_file=None)  # type: ignore[call-arg]
    assert 0 < default.worker_heartbeat_seconds <= default.worker_stale_lock_seconds / 3
    ok = Settings(_env_file=None, worker_stale_lock_seconds=3, worker_heartbeat_seconds=1)  # type: ignore[call-arg]
    assert ok.worker_heartbeat_seconds == 1
    for beat in (3.0, 5.0, 0.0):
        with pytest.raises(ValueError, match="WORKER_HEARTBEAT_SECONDS"):
            Settings(_env_file=None, worker_stale_lock_seconds=3, worker_heartbeat_seconds=beat)  # type: ignore[call-arg]
