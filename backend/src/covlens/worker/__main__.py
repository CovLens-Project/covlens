"""Worker entry point: `python -m covlens.worker`."""

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from covlens.db.session import (
    make_async_engine,
    make_async_session_factory,
    make_sync_engine,
    make_sync_session_factory,
)
from covlens.graph.deps import NodeDeps
from covlens.graph.handlers import make_run_handlers
from covlens.graph.runner import open_runner
from covlens.llm.calllog import SqlCallLog
from covlens.llm.client import make_backend
from covlens.logging import configure_logging
from covlens.search.embedder import get_embedder
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage
from covlens.worker.loop import Worker, install_signal_handlers
from covlens.worker.queue import JobQueue

logger = logging.getLogger("covlens.worker")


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
        deps = NodeDeps(
            storage=S3Storage.from_settings(settings),
            embedder=get_embedder(settings),
            call_log=SqlCallLog(llm_log_scope),
            llm_backend=make_backend(settings),
            market_fetcher=None,  # B-08 (Elexon adapter) is pending, I-27
        )
        async with open_runner(sessions, deps=deps) as runner:
            worker = Worker(JobQueue(sessions), settings)
            for kind, handler in make_run_handlers(runner).items():
                worker.register(kind, handler)
            install_signal_handlers(worker)
            await worker.run()
    finally:
        await engine.dispose()
        sync_engine.dispose()


def main() -> None:
    configure_logging(get_settings())
    asyncio.run(run())


if __name__ == "__main__":
    main()
