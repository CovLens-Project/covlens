"""Worker entry point: `python -m covlens.worker`."""

import asyncio
import logging

from covlens.db.session import make_async_engine, make_async_session_factory
from covlens.logging import configure_logging
from covlens.settings import get_settings
from covlens.worker.loop import Worker, install_signal_handlers
from covlens.worker.queue import JobQueue

logger = logging.getLogger("covlens.worker")


async def run() -> None:
    settings = get_settings()
    engine = make_async_engine()
    try:
        worker = Worker(JobQueue(make_async_session_factory(engine)), settings)
        install_signal_handlers(worker)
        await worker.run()
    finally:
        await engine.dispose()


def main() -> None:
    configure_logging(get_settings())
    asyncio.run(run())


if __name__ == "__main__":
    main()
