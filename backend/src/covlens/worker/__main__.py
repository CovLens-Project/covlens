"""Worker entry point: `python -m covlens.worker`."""

import asyncio
import logging
from collections.abc import Iterator
from contextlib import AsyncExitStack, contextmanager

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from covlens.db.session import (
    make_async_engine,
    make_async_session_factory,
    make_sync_engine,
    make_sync_session_factory,
)
from covlens.domain.types import JobKind
from covlens.graph.deps import NodeDeps
from covlens.graph.handlers import JobHandler, make_run_handlers
from covlens.graph.ingest_handler import make_ingest_handlers
from covlens.graph.runner import GraphRunner, open_runner
from covlens.ingest.pipeline import PipelineDeps
from covlens.llm.calllog import SqlCallLog
from covlens.llm.client import make_backend
from covlens.logging import configure_logging
from covlens.search.embedder import get_embedder
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage
from covlens.tools.market import ElexonClient, make_market_fetcher
from covlens.worker.loop import Worker, install_signal_handlers
from covlens.worker.queue import MAX_ATTEMPTS, JobQueue

logger = logging.getLogger("covlens.worker")


def build_handlers(
    runner: GraphRunner, sessions: async_sessionmaker[AsyncSession], deps: PipelineDeps
) -> dict[JobKind, JobHandler]:
    """Every job kind the API enqueues needs a handler here; an unknown kind fails (I-47)."""
    return {
        **make_run_handlers(runner),
        **make_ingest_handlers(sessions, deps, max_attempts=MAX_ATTEMPTS),
    }


async def run() -> None:
    settings = get_settings()
    engine = make_async_engine()
    sync_engine = make_sync_engine()
    sync_sessions = make_sync_session_factory(sync_engine)

    @contextmanager
    def llm_log_scope() -> Iterator[Session]:
        # Its own short transaction, so a call record survives a node that rolls back.
        session = sync_sessions()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    try:
        sessions = make_async_session_factory(engine)
        storage = S3Storage.from_settings(settings)
        async with AsyncExitStack() as stack:
            market_fetcher = None
            if settings.market_fetch_enabled:
                # The HTTP client lives as long as the worker (B-08).
                http = await stack.enter_async_context(
                    httpx.AsyncClient(
                        base_url=settings.elexon_base_url, timeout=settings.elexon_timeout_seconds
                    )
                )
                elexon = ElexonClient(http, backoff_s=settings.elexon_retry_backoff_seconds)
                market_fetcher = make_market_fetcher(sessions, storage, elexon)
            deps = NodeDeps(
                storage=storage,
                embedder=get_embedder(settings),
                call_log=SqlCallLog(llm_log_scope),
                llm_backend=make_backend(settings),
                market_fetcher=market_fetcher,
            )
            await _serve(sessions, deps)
    finally:
        await engine.dispose()
        sync_engine.dispose()


async def _serve(sessions: async_sessionmaker[AsyncSession], deps: NodeDeps) -> None:
    async with open_runner(sessions, deps=deps) as runner:
        worker = Worker(JobQueue(sessions), get_settings())
        for kind, handler in build_handlers(runner, sessions, deps).items():
            worker.register(kind, handler)
        install_signal_handlers(worker)
        await worker.run()


def main() -> None:
    configure_logging(get_settings())
    asyncio.run(run())


if __name__ == "__main__":
    main()
