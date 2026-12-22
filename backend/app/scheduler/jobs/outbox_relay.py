"""Scheduled interval job that drains the Transactional Outbox (ADR-015)."""

from typing import Any, Dict

from app.core.database import SessionLocal
from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority
from app.services.outbox_relay_service import OutboxRelayService


class OutboxRelayJob(AbstractJob):
    id = "outbox_relay"
    name = "Outbox Relay Job"
    description = (
        "Claims pending outbox_events using SKIP LOCKED and publishes them via EventBus."
    )
    enabled = True
    max_retries = 1
    retry_delay_seconds = 5
    version = "1.0"
    priority = JobPriority.HIGH
    tags = ["events", "outbox", "reliability"]

    def __init__(self, relay_service: OutboxRelayService | None = None) -> None:
        self._relay_service = relay_service or OutboxRelayService()

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        seconds = int(getattr(settings, "outbox_poll_seconds", 5))
        return {"trigger": "interval", "seconds": max(1, seconds)}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        batch_size = int(getattr(ctx.settings, "outbox_batch_size", 50))
        lease_seconds = int(getattr(ctx.settings, "outbox_lease_seconds", 60))
        self._relay_service.lease_seconds = max(1, lease_seconds)
        with SessionLocal() as db:
            stats = self._relay_service.process_batch(db, batch_size=batch_size)
        if (
            stats["claimed"] > 0
            or stats["reaped_retried"] > 0
            or stats["reaped_failed"] > 0
        ):
            ctx.logger.info(
                "Outbox relay cycle completed.",
                extra={"component": "outbox_relay", **stats},
            )

    def publish_events(self, ctx: JobContext) -> None:
        pass
