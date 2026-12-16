import asyncio
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from covlens.db.session import make_async_engine, make_async_session_factory
from covlens.domain.types import JobKind
from covlens.worker.queue import JobQueue

from .conftest import get_test_database_url


async def _row(sessions: async_sessionmaker[AsyncSession], job_id: uuid.UUID) -> dict[str, object]:
    async with sessions() as s:
        res = await s.execute(
            text("SELECT status, attempts, locked_at, last_error FROM jobs WHERE id = :i"),
            {"i": job_id},
        )
        return dict(res.mappings().one())


async def test_async_session_connects(async_engine: AsyncEngine) -> None:
    # I-09: sqlalchemy[asyncio] (greenlet) makes the async engine actually usable.
    async with async_engine.connect() as conn:
        assert (await conn.execute(text("SELECT 1"))).scalar_one() == 1


async def test_claim_marks_running_and_counts_attempt(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    job_id = await queue.enqueue(JobKind.RUN_START, {"a": 1})
    job = await queue.claim_one()
    assert job is not None and job.id == job_id and job.attempts == 1
    assert job.payload == {"a": 1}
    row = await _row(sessions, job_id)
    assert row["status"] == "running" and row["locked_at"] is not None
    assert await queue.claim_one() is None


async def test_claim_in_created_order(queue: JobQueue) -> None:
    ids = [await queue.enqueue(JobKind.DOCUMENT_INGEST, {"n": n}) for n in range(3)]
    claimed = [(await queue.claim_one()).id for _ in ids]  # type: ignore[union-attr]
    assert claimed == ids


async def test_two_workers_never_claim_same_job(queue: JobQueue) -> None:
    other_engine = make_async_engine(get_test_database_url())
    other = JobQueue(make_async_session_factory(other_engine))
    try:
        ids = {await queue.enqueue(JobKind.DOCUMENT_INGEST, {"n": n}) for n in range(20)}

        async def drain(q: JobQueue) -> list[uuid.UUID]:
            got: list[uuid.UUID] = []
            while (job := await q.claim_one()) is not None:
                got.append(job.id)
                await asyncio.sleep(0)
            return got

        a, b = await asyncio.gather(drain(queue), drain(other))
        assert len(a) + len(b) == 20
        assert set(a).isdisjoint(b)
        assert set(a) | set(b) == ids
        assert a and b  # both actually competed
    finally:
        await other_engine.dispose()


async def test_three_failures_end_failed(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    job_id = await queue.enqueue(JobKind.RUN_START, {})
    for attempt in (1, 2, 3):
        job = await queue.claim_one()
        assert job is not None and job.attempts == attempt
        status = await queue.fail(job, ValueError("boom"))
        assert status == ("queued" if attempt < 3 else "failed")
    row = await _row(sessions, job_id)
    assert row["status"] == "failed" and row["attempts"] == 3
    assert row["last_error"] == "ValueError: boom"
    assert await queue.claim_one() is None


async def test_success_after_two_failures_is_done(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    job_id = await queue.enqueue(JobKind.RUN_START, {})
    for _ in range(2):
        job = await queue.claim_one()
        assert job is not None
        await queue.fail(job, RuntimeError("x"))
    job = await queue.claim_one()
    assert job is not None
    await queue.complete(job)
    row = await _row(sessions, job_id)
    assert row["status"] == "done" and row["attempts"] == 3 and row["last_error"] is None


async def test_last_error_is_short_and_masked(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    job_id = await queue.enqueue(JobKind.RUN_START, {})
    job = await queue.claim_one()
    assert job is not None
    await queue.fail(job, ValueError("Bearer abc.def " + "x" * 1000))
    err = str((await _row(sessions, job_id))["last_error"])
    assert len(err) <= 300 and "abc.def" not in err


async def test_stale_running_job_is_reclaimed_keeping_attempts(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    stale_id = await queue.enqueue(JobKind.RUN_START, {})
    fresh_id = await queue.enqueue(JobKind.RUN_START, {})
    await queue.claim_one()
    await queue.claim_one()
    async with sessions() as s, s.begin():
        await s.execute(
            text("UPDATE jobs SET locked_at = now() - interval '2 hours' WHERE id = :i"),
            {"i": stale_id},
        )
    assert await queue.reclaim_stale(900) == 1
    assert (await _row(sessions, stale_id))["status"] == "queued"
    assert (await _row(sessions, fresh_id))["status"] == "running"
    again = await queue.claim_one()
    assert again is not None and again.id == stale_id and again.attempts == 2


async def test_stale_job_out_of_attempts_fails(
    queue: JobQueue, sessions: async_sessionmaker[AsyncSession]
) -> None:
    job_id = await queue.enqueue(JobKind.RUN_START, {})
    async with sessions() as s, s.begin():
        await s.execute(
            text(
                "UPDATE jobs SET status='running', attempts=3,"
                " locked_at = now() - interval '2 hours' WHERE id = :i"
            ),
            {"i": job_id},
        )
    assert await queue.reclaim_stale(900) == 1
    assert (await _row(sessions, job_id))["status"] == "failed"
