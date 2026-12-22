"""Dedicated background scheduler worker entrypoint (Phase 4 deployment model).

Run as a single standalone process/container alongside multi-worker API servers
(with ENABLE_SCHEDULER=false on API processes) to prevent duplicate job execution:

    python -m app.scheduler.worker
"""

import logging
import signal
import threading

from app.core.config import settings
from app.core.logging import setup_logging
from app.scheduler.bootstrap import SchedulerBootstrap

logger = logging.getLogger(__name__)


def run_worker(stop_event: threading.Event | None = None) -> None:
    """Start SchedulerBootstrap in a dedicated process and shut down cleanly on signal."""
    setup_logging()
    settings.validate_security_settings()

    # Ensure event subscribers are registered before jobs emit domain events
    from app.core.events.subscribers import register_all_subscribers

    register_all_subscribers()

    shutdown_event = stop_event or threading.Event()

    def _handle_signal(signum: int, _frame) -> None:
        logger.info("Received signal %s; shutting down scheduler worker...", signum)
        shutdown_event.set()

    if stop_event is None:
        signal.signal(signal.SIGTERM, _handle_signal)
        signal.signal(signal.SIGINT, _handle_signal)

    bootstrap = SchedulerBootstrap()
    bootstrap.bootstrap()
    logger.info("LEVELUP AI dedicated scheduler worker started.")

    try:
        while not shutdown_event.is_set():
            shutdown_event.wait(timeout=1.0)
    finally:
        bootstrap.shutdown()
        logger.info("LEVELUP AI dedicated scheduler worker stopped.")


if __name__ == "__main__":
    run_worker()
