"""Scheduled interval job that expires past-due PENDING trades (Sprint 7 Module 2)."""

from typing import Any, Dict

from app.core.database import SessionLocal
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority
from app.services.trade_service import TradeService


class TradeExpirationJob(AbstractJob):
    id = "trade_expiration"
    name = "Trade Expiration Job"
    description = (
        "Transitions past-due PENDING player-to-player trades to EXPIRED atomically."
    )
    enabled = True
    max_retries = 1
    retry_delay_seconds = 10
    version = "1.0"
    priority = JobPriority.NORMAL
    tags = ["trades", "economy", "expiration"]

    def __init__(self, trade_service: TradeService | None = None) -> None:
        self._trade_service = trade_service or TradeService()

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        seconds = int(getattr(settings, "trade_expiration_poll_seconds", 60))
        return {"trigger": "interval", "seconds": max(1, seconds)}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        batch_size = int(getattr(ctx.settings, "trade_expiration_batch_size", 100))
        with SessionLocal() as db:
            expired_count = self._trade_service.expire_due_trades(
                SQLAlchemyUnitOfWork(db), limit=batch_size
            )
        if expired_count > 0:
            ctx.logger.info(
                "Trade expiration cycle completed.",
                extra={"component": "trade_expiration", "expired_count": expired_count},
            )

    def publish_events(self, ctx: JobContext) -> None:
        pass
