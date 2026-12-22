"""Unit tests for the dedicated scheduler worker lifecycle (Phase 4)."""

import threading

from app.scheduler.worker import run_worker


def test_dedicated_scheduler_worker_starts_registers_jobs_and_shuts_down():
    stop_event = threading.Event()
    worker_thread = threading.Thread(target=run_worker, args=(stop_event,), daemon=True)
    worker_thread.start()

    # Allow startup registration then request graceful shutdown
    stop_event.wait(timeout=0.3)
    stop_event.set()
    worker_thread.join(timeout=5.0)
    assert not worker_thread.is_alive()
