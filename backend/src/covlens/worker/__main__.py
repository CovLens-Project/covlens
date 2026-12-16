"""Worker entry point: `python -m covlens.worker`. The queue loop arrives with task A-02."""

import logging

from covlens.logging import configure_logging
from covlens.settings import get_settings

logger = logging.getLogger("covlens.worker")


def main() -> None:
    configure_logging(get_settings())
    logger.info("worker skeleton started; queue loop is implemented in A-02")


if __name__ == "__main__":
    main()
