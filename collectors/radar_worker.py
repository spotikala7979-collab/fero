from __future__ import annotations

import signal
import time

from app.core.logging import configure_logging, get_logger
from app.engines.radar import radar_engine

logger = get_logger(__name__)
_running = True


def _handle_signal(signum: int, _frame: object) -> None:
    global _running
    logger.info("Radar worker received signal %s", signum)
    _running = False
    radar_engine.stop()


def main() -> None:
    configure_logging()
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    logger.info("Starting radar worker")
    radar_engine.start()
    try:
        while _running:
            time.sleep(1)
    finally:
        radar_engine.stop()
        logger.info("Radar worker stopped")


if __name__ == "__main__":
    main()
