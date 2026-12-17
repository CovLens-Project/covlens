"""Worker loop: N concurrent slots pull jobs, dispatch by kind, stop gracefully (02 §3).

Async because the worker is I/O bound (DB, S3, LLM) and the API/worker share async
sessions (backend/CLAUDE.md). Real handlers (run start/resume, document ingest) are
registered by the D and B tracks; unknown kinds fail.
"""

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable

from covlens.domain.types import JobKind
from covlens.settings import Settings
from covlens.worker.queue import ClaimedJob, JobQueue

logger = logging.getLogger("covlens.worker")

Handler = Callable[[ClaimedJob], Awaitable[None]]


class UnknownJobKind(Exception):
    pass


class WorkerDbUnavailable(Exception):
    """A queue operation kept failing; the worker stops so the container restarts
    instead of quietly running with fewer slots (I-21)."""


class Worker:
    def __init__(
        self,
        queue: JobQueue,
        settings: Settings,
        handlers: dict[JobKind, Handler] | None = None,
        *,
        db_retry_base_seconds: float = 1.0,
        db_retry_max_seconds: float = 30.0,
        db_max_consecutive_failures: int = 8,
    ) -> None:
        self._queue = queue
        self._settings = settings
        self._db_retry_base = db_retry_base_seconds
        self._db_retry_max = db_retry_max_seconds
        self._db_max_failures = db_max_consecutive_failures
        self._handlers: dict[str, Handler] = {k.value: h for k, h in (handlers or {}).items()}
        self.stop_event = asyncio.Event()

    def register(self, kind: JobKind, handler: Handler) -> None:
        self._handlers[kind.value] = handler

    def stop(self) -> None:
        self.stop_event.set()

    async def process(self, job: ClaimedJob) -> None:
        handler = self._handlers.get(job.kind)
        error: Exception | None = None
        # Without renewal a handler longer than the stale-lock time gets reclaimed and
        # run twice (I-21 follow-up).
        heartbeat = asyncio.create_task(self._heartbeat(job), name=f"heartbeat-{job.id}")
        try:
            if handler is None:
                raise UnknownJobKind(job.kind)
            await handler(job)
        except Exception as exc:
            # Handler failures are recorded on the job, never swallowed silently.
            logger.exception("job handler raised", extra={"job_id": str(job.id)})
            error = exc
        finally:
            # Also runs on cancellation: the renewal must never outlive the handler.
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
        if error is not None:
            failure = error
            await self._db("fail", lambda: self._queue.fail(job, failure))
        else:
            await self._db("complete", lambda: self._queue.complete(job))

    async def _heartbeat(self, job: ClaimedJob) -> None:
        interval = self._settings.worker_heartbeat_seconds
        while True:
            await asyncio.sleep(interval)
            try:
                owned = await self._db("renew_lock", lambda: self._queue.renew_lock(job))
            except Exception:
                # A failed renewal must not kill the handler; the next tick retries.
                logger.exception("lock renewal failed", extra={"job_id": str(job.id)})
                continue
            if not owned:
                logger.warning(
                    "lock lost: job was reclaimed while running",
                    extra={"job_id": str(job.id), "kind": job.kind},
                )
                return

    async def _db[T](self, operation: str, call: Callable[[], Awaitable[T]]) -> T:
        """Run a queue call, retrying DB errors with capped exponential backoff.
        Past the failure limit the error is raised and the slot (and worker) stops."""
        failures = 0
        while True:
            try:
                return await call()
            except Exception as exc:
                failures += 1
                logger.exception(
                    "queue operation failed",
                    extra={"operation": operation, "consecutive_failures": failures},
                )
                if failures >= self._db_max_failures:
                    raise WorkerDbUnavailable(f"{operation} failed {failures} times") from exc
                delay = min(self._db_retry_base * 2 ** (failures - 1), self._db_retry_max)
                await asyncio.sleep(delay)

    async def _wait_stop(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.stop_event.wait(), timeout=seconds)

    async def _slot(self) -> None:
        while not self.stop_event.is_set():
            job = await self._db("claim", self._queue.claim_one)
            if job is None:
                await self._wait_stop(self._settings.worker_poll_interval_seconds)
                continue
            await self.process(job)

    async def _reclaimer(self) -> None:
        while not self.stop_event.is_set():
            await self._queue.reclaim_stale(self._settings.worker_stale_lock_seconds)
            await self._wait_stop(self._settings.worker_reclaim_interval_seconds)

    def _stop_on_crash(self, task: "asyncio.Task[None]") -> None:
        if not task.cancelled() and task.exception() is not None:
            logger.error("worker slot crashed; stopping worker", extra={"slot": task.get_name()})
            self.stop_event.set()

    async def run(self) -> None:
        """Run until `stop()`. In-flight jobs get `worker_shutdown_grace_seconds` to finish;
        any still running afterwards are cancelled and left `running`, so the stale-lock
        reclaim picks them up (their attempt is already counted)."""
        slots = [
            asyncio.create_task(self._slot(), name=f"slot-{i}")
            for i in range(max(1, self._settings.worker_concurrency))
        ]
        for task in slots:
            task.add_done_callback(self._stop_on_crash)
        reclaimer = asyncio.create_task(self._reclaimer(), name="reclaimer")
        logger.info("worker started", extra={"concurrency": len(slots)})
        try:
            await self.stop_event.wait()
            logger.info("worker stopping; waiting for in-flight jobs")
            _, pending = await asyncio.wait(
                slots, timeout=self._settings.worker_shutdown_grace_seconds
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        finally:
            reclaimer.cancel()
            for task in slots:
                task.cancel()
            await asyncio.gather(reclaimer, *slots, return_exceptions=True)
        # Surface slot crashes (not cancellation) instead of hiding them.
        for task in slots:
            if task.done() and not task.cancelled() and task.exception() is not None:
                raise task.exception()  # type: ignore[misc]
        logger.info("worker stopped")


def install_signal_handlers(worker: Worker) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, worker.stop)
