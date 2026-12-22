"""Daily reset scheduler job implementation inheriting from SchedulerJob."""

from typing import Any, Dict

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.shared.scheduler.scheduler_job import JobContext, JobResult, SchedulerJob
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.quest_generation_engine import QuestGenerationEngine
from app.engines.quest_lifecycle_engine import QuestLifecycleEngine
from app.engines.streak_engine import StreakEngine
from app.repositories.daily_progress_repository import SQLAlchemyDailyProgressRepository
from app.repositories.hunter_quest_repository import SQLAlchemyHunterQuestRepository
from app.repositories.profile_repository import SQLAlchemyProfileRepository
from app.services.daily_reset_service import DailyResetService
from app.services.notification_service import NotificationService
from app.services.timeline_service import TimelineService


class DailyResetJob(SchedulerJob):
    """Scheduler job wrapping daily reset execution."""

    def __init__(self, service: DailyResetService | None = None) -> None:
        self.service = service

    @property
    def job_name(self) -> str:
        return "daily_reset_job"

    def _run_job(self, db: Session | AsyncSession, context: JobContext) -> JobResult:
        if isinstance(db, AsyncSession):
            raise NotImplementedError("AsyncSession execute support pending for sync daily reset service.")

        uow = SQLAlchemyUnitOfWork(db)
        streak_engine = StreakEngine(
            profile_repo=SQLAlchemyProfileRepository(),
            daily_progress_repo=SQLAlchemyDailyProgressRepository(),
        )

        service = self.service or DailyResetService(
            uow=uow,
            quest_generation_engine=QuestGenerationEngine(),
            quest_lifecycle_engine=QuestLifecycleEngine(),
            timeline_service=TimelineService(),
            notification_service=NotificationService(),
            hunter_quest_repository=SQLAlchemyHunterQuestRepository(),
            streak_engine=streak_engine,
        )

        reset_date = context.parameters.get("reset_date", context.started_at.date())
        reset_result = service.run(reset_date=reset_date)

        stats = reset_result.statistics
        metrics: Dict[str, Any] = {
            "quests_generated": stats.quests_generated,
            "quests_expired": stats.quests_expired,
            "quests_archived": stats.quests_archived,
            "streaks_updated": stats.streaks_updated,
        }

        return JobResult.ok(
            context=context,
            processed_count=stats.users_processed,
            duration_ms=reset_result.duration_ms,
            metrics=metrics,
        )
