"""Worker entry point: `python -m covlens.worker`. The queue loop arrives with task A-02."""

import logging

logger = logging.getLogger("covlens.worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("worker skeleton started; queue loop is implemented in A-02")


if __name__ == "__main__":
    main()
