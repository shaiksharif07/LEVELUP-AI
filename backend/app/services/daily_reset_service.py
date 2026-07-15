import datetime
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Tuple

from app.core.events.base_event import DailyResetCompletedEvent, DomainEvent
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.quest_generation_engine import QuestGenerationEngine
from app.engines.quest_lifecycle_engine import QuestLifecycleEngine
from app.engines.streak_engine import StreakEngine
from app.repositories.hunter_quest_repository import HunterQuestRepository
from app.services.notification_service import NotificationService
from app.services.timeline_service import TimelineService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DailyResetContext:
    reset_date: datetime.date
    scheduler_id: str = "default"
    dry_run: bool = False
    archive_after_days: int = 30
    started_at: datetime.datetime = field(
        default_factory=lambda: datetime.datetime.now(datetime.UTC)
    )
    correlation_id: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass
class DailyResetStatistics:
    users_processed: int = 0
    quests_generated: int = 0
    quests_expired: int = 0
    quests_archived: int = 0
    streaks_updated: int = 0
    notifications_created: int = 0


@dataclass
class DailyResetResult:
    success: bool
    statistics: DailyResetStatistics = field(default_factory=DailyResetStatistics)
    duration_ms: float = 0.0
    stage_timings: Dict[str, float] = field(default_factory=dict)
    events: List[DomainEvent] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


PipelineStep = Callable[[DailyResetContext, DailyResetStatistics], None]


class DailyResetService:
    def __init__(
        self,
        uow: AbstractUnitOfWork,
        quest_generation_engine: QuestGenerationEngine,
        quest_lifecycle_engine: QuestLifecycleEngine,
        timeline_service: TimelineService,
        notification_service: NotificationService,
        hunter_quest_repository: HunterQuestRepository,
        streak_engine: StreakEngine,
    ):
        self.uow = uow
        self.quest_generation_engine = quest_generation_engine
        self.quest_lifecycle_engine = quest_lifecycle_engine
        self.timeline_service = timeline_service
        self.notification_service = notification_service
        self.hunter_quest_repository = hunter_quest_repository
        self.streak_engine = streak_engine
        self._events_to_publish: List[DomainEvent] = []
        self._warnings: List[str] = []

    def run(
        self,
        reset_date: datetime.date,
        scheduler_id: str = "default",
        dry_run: bool = False,
        archive_after_days: int = 30,
    ) -> DailyResetResult:
        start_time = time.perf_counter()
        ctx = DailyResetContext(
            reset_date=reset_date,
            scheduler_id=scheduler_id,
            dry_run=dry_run,
            archive_after_days=archive_after_days,
        )
        stats = DailyResetStatistics()
        stage_timings: Dict[str, float] = {}
        self._events_to_publish = []
        self._warnings = []

        logger.info(
            "Daily reset starting for date: %s",
            reset_date,
            extra={
                "component": "scheduler",
                "correlation_id": str(ctx.correlation_id),
                "scheduler_id": scheduler_id,
                "dry_run": dry_run,
            },
        )

        pipeline: List[Tuple[str, PipelineStep]] = [
            ("expire_quests", self._expire_active_quests),
            ("archive_failed", self._archive_failed_quests),
            ("generate_quests", self._generate_daily_quests),
            ("update_streaks", self._update_login_streaks),
            ("reset_counters", self._reset_daily_counters),
            ("grant_bonus", self._grant_daily_bonus),
            ("create_timeline", self._create_timeline_entries),
            ("queue_notifications", self._queue_notifications),
        ]

        try:
            with self.uow:
                for stage_name, step in pipeline:
                    stage_start = time.perf_counter()
                    step(ctx, stats)
                    stage_timings[stage_name] = (
                        time.perf_counter() - stage_start
                    ) * 1000.0

            duration_ms = (time.perf_counter() - start_time) * 1000.0

            completion_event = DailyResetCompletedEvent(
                reset_date=reset_date,
                users_processed=stats.users_processed,
                quests_generated=stats.quests_generated,
                quests_expired=stats.quests_expired,
                duration_ms=duration_ms,
            )
            completion_event.data["correlation_id"] = str(ctx.correlation_id)
            self._events_to_publish.append(completion_event)

            logger.info(
                "Daily reset completed in %.2f ms.",
                duration_ms,
                extra={
                    "component": "scheduler",
                    "correlation_id": str(ctx.correlation_id),
                },
            )

            return DailyResetResult(
                success=True,
                statistics=stats,
                duration_ms=duration_ms,
                stage_timings=stage_timings,
                events=self._events_to_publish,
                warnings=self._warnings,
            )
        except Exception:
            logger.exception(
                "Daily reset failed for date: %s",
                reset_date,
                extra={
                    "component": "scheduler",
                    "correlation_id": str(ctx.correlation_id),
                },
            )
            raise

    def _expire_active_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        expired_quests = self.hunter_quest_repository.find_expired_active_quests(
            self.uow, ctx.started_at
        )
        batch_res = self.quest_lifecycle_engine.fail_quests(
            self.uow, expired_quests, reason="Quest expired during daily reset."
        )

        stats.quests_expired = batch_res.processed_count
        self._warnings.extend(batch_res.warnings)

        # Propagate correlation ID
        for event in batch_res.events:
            event.data["correlation_id"] = str(ctx.correlation_id)
            self._events_to_publish.append(event)

    def _archive_failed_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        archive_threshold = ctx.started_at - datetime.timedelta(
            days=ctx.archive_after_days
        )
        candidates = self.hunter_quest_repository.find_archive_candidates(
            self.uow, archive_threshold
        )
        batch_res = self.quest_lifecycle_engine.archive_quests(self.uow, candidates)

        stats.quests_archived = batch_res.processed_count
        self._warnings.extend(batch_res.warnings)

        # Propagate correlation ID
        for event in batch_res.events:
            event.data["correlation_id"] = str(ctx.correlation_id)
            self._events_to_publish.append(event)

    def _generate_daily_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        pass

    def _update_login_streaks(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        daily_quests = self.hunter_quest_repository.find_daily_quests_by_date(
            self.uow, ctx.reset_date
        )
        batch_res = self.streak_engine.process_daily_streaks(
            self.uow, ctx.reset_date, ctx.started_at, daily_quests
        )

        stats.users_processed = batch_res.processed_count
        stats.streaks_updated = (
            batch_res.streaks_incremented + batch_res.streaks_broken
        )

        # Propagate correlation ID
        for event in batch_res.events:
            event.data["correlation_id"] = str(ctx.correlation_id)
            self._events_to_publish.append(event)

    def _reset_daily_counters(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        pass

    def _grant_daily_bonus(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        pass

    def _create_timeline_entries(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        pass

    def _queue_notifications(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        pass
