"""Worker entry point: `python -m covlens.worker`."""

import asyncio
import logging

from covlens.db.session import make_async_engine, make_async_session_factory
from covlens.graph.handlers import make_run_handlers
from covlens.graph.runner import open_runner
from covlens.logging import configure_logging
from covlens.settings import get_settings
from covlens.worker.loop import Worker, install_signal_handlers
from covlens.worker.queue import JobQueue

logger = logging.getLogger("covlens.worker")


async def run() -> None:
    settings = get_settings()
    engine = make_async_engine()
    try:
        sessions = make_async_session_factory(engine)
        async with open_runner(sessions) as runner:
            worker = Worker(JobQueue(sessions), settings)
            for kind, handler in make_run_handlers(runner).items():
                worker.register(kind, handler)
            install_signal_handlers(worker)
            await worker.run()
    finally:
        await engine.dispose()


def main() -> None:
    configure_logging(get_settings())
    asyncio.run(run())


if __name__ == "__main__":
    main()
