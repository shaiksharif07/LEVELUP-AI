"""Scheduled interval job that expires past-due active quests (Sprint 7 Module 6)."""

from typing import Any, Dict

from app.core.database import SessionLocal
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.quest_lifecycle_engine import QuestLifecycleEngine
from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority


class QuestExpirationJob(AbstractJob):
    id = "quest_expiration"
    name = "Quest Expiration Job"
    description = (
        "Transitions past-due active HunterQuest records to EXPIRED atomically."
    )
    enabled = True
    max_retries = 1
    retry_delay_seconds = 10
    version = "1.0"
    priority = JobPriority.NORMAL
    tags = ["quests", "progression", "expiration"]

    def __init__(self, lifecycle_engine: QuestLifecycleEngine | None = None) -> None:
        self._lifecycle_engine = lifecycle_engine or QuestLifecycleEngine()

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        seconds = int(getattr(settings, "quest_expiration_poll_seconds", 60))
        return {"trigger": "interval", "seconds": max(1, seconds)}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        batch_size = int(getattr(ctx.settings, "quest_expiration_batch_size", 100))
        with SessionLocal() as db:
            expired_count = self._lifecycle_engine.expire_due_quests(
                SQLAlchemyUnitOfWork(db), limit=batch_size
            )
        if expired_count > 0:
            ctx.logger.info(
                "Quest expiration cycle completed.",
                extra={"component": "quest_expiration", "expired_count": expired_count},
            )

    def publish_events(self, ctx: JobContext) -> None:
        pass
