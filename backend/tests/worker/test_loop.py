import asyncio
from collections.abc import Awaitable, Callable

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import JobKind
from covlens.settings import Settings
from covlens.worker.loop import Worker
from covlens.worker.queue import ClaimedJob, JobQueue


def make_settings(**kw: float) -> Settings:
    base = {"worker_poll_interval_seconds": 0.05, "worker_reclaim_interval_seconds": 60.0}
    return Settings(**{**base, **kw})  # type: ignore[arg-type]


async def statuses(sessions: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessions() as s:
        res = await s.execute(text("SELECT status FROM jobs ORDER BY created_at"))
        return [r[0] for r in res]


async def until(predicate: Callable[[], Awaitable[bool]], limit: float = 10.0) -> None:
    async with asyncio.timeout(limit):
        while not await predicate():  # noqa: ASYNC110 - polling a DB row, no event to await
            await asyncio.sleep(0.02)


async def test_dispatches_to_registered_handler_and_completes(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    seen: list[ClaimedJob] = []

    async def handler(job: ClaimedJob) -> None:
        seen.append(job)

    await queue.enqueue(JobKind.DOCUMENT_INGEST, {"k": 1})
    worker = Worker(queue, make_settings(), {JobKind.DOCUMENT_INGEST: handler})
    task = asyncio.create_task(worker.run())
    await until(lambda: _all(sessions, "done"))
    worker.stop()
    await asyncio.wait_for(task, 5)
    assert [j.payload for j in seen] == [{"k": 1}]


async def _all(sessions: async_sessionmaker[AsyncSession], status: str) -> bool:
    got = await statuses(sessions)
    return bool(got) and all(s == status for s in got)


async def test_unknown_kind_fails_after_attempts(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await queue.enqueue(JobKind.RUN_RESUME, {})
    worker = Worker(queue, make_settings())
    task = asyncio.create_task(worker.run())
    await until(lambda: _all(sessions, "failed"))
    worker.stop()
    await asyncio.wait_for(task, 5)
    async with sessions() as s:
        err = (await s.execute(text("SELECT last_error FROM jobs"))).scalar_one()
    assert err.startswith("UnknownJobKind")


async def test_failing_handler_retried_then_done(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    calls = 0

    async def flaky(job: ClaimedJob) -> None:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("transient")

    await queue.enqueue(JobKind.RUN_START, {})
    worker = Worker(queue, make_settings(), {JobKind.RUN_START: flaky})
    task = asyncio.create_task(worker.run())
    await until(lambda: _all(sessions, "done"))
    worker.stop()
    await asyncio.wait_for(task, 5)
    assert calls == 3


async def test_stop_signal_finishes_in_flight_job_and_takes_no_new_one(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    handled: list[int] = []

    async def slow(job: ClaimedJob) -> None:
        handled.append(job.payload["n"])
        started.set()
        await release.wait()

    for n in range(3):
        await queue.enqueue(JobKind.RUN_START, {"n": n})
    worker = Worker(queue, make_settings(worker_concurrency=1), {JobKind.RUN_START: slow})
    task = asyncio.create_task(worker.run())
    await asyncio.wait_for(started.wait(), 5)
    worker.stop()  # what the SIGTERM/SIGINT handler calls
    await asyncio.sleep(0.2)
    assert not task.done()  # still waiting for the in-flight job
    release.set()
    await asyncio.wait_for(task, 5)
    assert handled == [0]
    assert await statuses(sessions) == ["done", "queued", "queued"]


async def test_shutdown_grace_expiry_leaves_job_running_for_reclaim(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    started = asyncio.Event()

    async def stuck(job: ClaimedJob) -> None:
        started.set()
        await asyncio.Event().wait()

    await queue.enqueue(JobKind.RUN_START, {})
    worker = Worker(
        queue,
        make_settings(worker_concurrency=1, worker_shutdown_grace_seconds=0.2),
        {JobKind.RUN_START: stuck},
    )
    task = asyncio.create_task(worker.run())
    await asyncio.wait_for(started.wait(), 5)
    worker.stop()
    await asyncio.wait_for(task, 5)
    assert await statuses(sessions) == ["running"]


@pytest.mark.parametrize("concurrency", [1, 3])
async def test_concurrency_setting_limits_parallel_jobs(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession], concurrency: int
) -> None:
    active = 0
    peak = 0

    async def handler(job: ClaimedJob) -> None:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.15)
        active -= 1

    for _ in range(6):
        await queue.enqueue(JobKind.DOCUMENT_INGEST, {})
    worker = Worker(
        queue,
        make_settings(worker_concurrency=concurrency),
        {JobKind.DOCUMENT_INGEST: handler},
    )
    task = asyncio.create_task(worker.run())
    await until(lambda: _all(sessions, "done"))
    worker.stop()
    await asyncio.wait_for(task, 5)
    assert peak == concurrency


async def test_idle_worker_sleeps_instead_of_spinning(queue: JobQueue) -> None:
    claims = 0
    real = queue.claim_one

    async def counting() -> ClaimedJob | None:
        nonlocal claims
        claims += 1
        return await real()

    queue.claim_one = counting  # type: ignore[method-assign]
    worker = Worker(queue, make_settings(worker_concurrency=1, worker_poll_interval_seconds=0.2))
    task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.5)
    worker.stop()
    await asyncio.wait_for(task, 5)
    assert claims <= 5
