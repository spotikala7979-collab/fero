from __future__ import annotations

import signal
import time

from app.core.logging import configure_logging, get_logger
from app.engines.whale import whale_engine

logger = get_logger(__name__)
_running = True


def _handle_signal(signum: int, _frame: object) -> None:
    global _running
    logger.info("Whale worker received signal %s", signum)
    _running = False
    whale_engine.stop()


def main() -> None:
    configure_logging()
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    logger.info("Starting whale worker")
    whale_engine.start()
    try:
        while _running:
            time.sleep(1)
    finally:
        whale_engine.stop()
        logger.info("Whale worker stopped")


if __name__ == "__main__":
    main()
