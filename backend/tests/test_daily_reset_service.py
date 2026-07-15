import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.core.events.base_event import SYSTEM_USER_ID, DailyResetCompletedEvent
from app.core.events.event_types import EventType
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.quest_lifecycle_engine import QuestLifecycleEngine
from app.models.quest import (
    HunterQuest,
    Quest,
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestStatus,
)
from app.models.user import User
from app.repositories.hunter_quest_repository import SQLAlchemyHunterQuestRepository
from app.services.daily_reset_service import (
    DailyResetContext,
    DailyResetResult,
    DailyResetService,
    DailyResetStatistics,
)


class InstrumentedDailyResetService(DailyResetService):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stages_called = []

    def _expire_active_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("expire_quests")
        super()._expire_active_quests(ctx, stats)

    def _archive_failed_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("archive_failed")
        super()._archive_failed_quests(ctx, stats)

    def _generate_daily_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("generate_quests")

    def _update_login_streaks(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("update_streaks")
        stats.users_processed = 42
        stats.streaks_updated = 42

    def _reset_daily_counters(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("reset_counters")

    def _grant_daily_bonus(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("grant_bonus")

    def _create_timeline_entries(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("create_timeline")

    def _queue_notifications(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("queue_notifications")
        stats.notifications_created = 3


def test_daily_reset_service_instantiation():
    uow = MagicMock()
    quest_gen = MagicMock()
    quest_lifecycle = MagicMock()
    timeline = MagicMock()
    notification = MagicMock()
    repo = MagicMock()

    service = DailyResetService(
        uow=uow,
        quest_generation_engine=quest_gen,
        quest_lifecycle_engine=quest_lifecycle,
        timeline_service=timeline,
        notification_service=notification,
        hunter_quest_repository=repo,
        streak_engine=MagicMock(),
    )

    assert service.uow is uow
    assert service.quest_generation_engine is quest_gen
    assert service.quest_lifecycle_engine is quest_lifecycle
    assert service.timeline_service is timeline
    assert service.notification_service is notification
    assert service.hunter_quest_repository is repo


def test_daily_reset_service_pipeline_execution(db_session):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyHunterQuestRepository()
    lifecycle_engine = QuestLifecycleEngine()

    service = InstrumentedDailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=lifecycle_engine,
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
        hunter_quest_repository=repo,
        streak_engine=MagicMock(),
    )

    reset_date = date(2026, 7, 15)
    result = service.run(reset_date=reset_date, scheduler_id="test_cron", dry_run=True)

    assert isinstance(result, DailyResetResult)
    assert result.success is True
    assert result.duration_ms >= 0.0

    # Verify execution order
    expected_order = [
        "expire_quests",
        "archive_failed",
        "generate_quests",
        "update_streaks",
        "reset_counters",
        "grant_bonus",
        "create_timeline",
        "queue_notifications",
    ]
    assert service.stages_called == expected_order

    # Verify default stats are aggregated
    assert result.statistics.quests_expired == 0
    assert result.statistics.users_processed == 42
    assert result.statistics.streaks_updated == 42
    assert result.statistics.notifications_created == 3


def test_daily_reset_completed_event_structure(db_session):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyHunterQuestRepository()
    lifecycle_engine = QuestLifecycleEngine()

    service = InstrumentedDailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=lifecycle_engine,
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
        hunter_quest_repository=repo,
        streak_engine=MagicMock(),
    )

    reset_date = date(2026, 7, 15)
    result = service.run(reset_date=reset_date)

    assert len(result.events) >= 1
    # Completion event should be the last one
    event = result.events[-1]

    assert isinstance(event, DailyResetCompletedEvent)
    assert event.event_type == EventType.DAILY_RESET_COMPLETED
    assert event.user_id == SYSTEM_USER_ID
    assert event.source == "DailyResetService"
    assert event.data["reset_date"] == "2026-07-15"
    assert event.data["users_processed"] == 42
    assert event.data["quests_generated"] == 0
    assert event.data["quests_expired"] == 0
    assert event.data["duration_ms"] == result.duration_ms
    assert "correlation_id" in event.data


def test_daily_reset_service_rollback_on_failure(db_session):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyHunterQuestRepository()

    # Create a failing engine
    class FailingLifecycleEngine(QuestLifecycleEngine):
        def fail_quests(self, *args, **kwargs):
            raise ValueError("Stale quest archiving failed")

    service = InstrumentedDailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=FailingLifecycleEngine(),
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
        hunter_quest_repository=repo,
        streak_engine=MagicMock(),
    )

    reset_date = date(2026, 7, 15)

    # Insert an expired quest so the failing method gets called
    user = User(
        username="rollback_user", email="rollback@levelup.ai", hashed_password="fake"
    )
    db_session.add(user)
    db_session.flush()

    quest = Quest(
        title="Rollback Quest",
        description="Fails.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    db_session.add(quest)
    db_session.flush()

    hq = HunterQuest(
        hunter_id=user.id,
        quest_id=quest.id,
        status=QuestStatus.ACCEPTED,
        current_progress=0,
        target_progress=1,
        completion_percentage=0.0,
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
    )
    db_session.add(hq)
    db_session.commit()

    # The exception must propagate and roll back
    with pytest.raises(ValueError, match="Stale quest archiving failed"):
        service.run(reset_date=reset_date)


def test_daily_reset_context_attributes():
    reset_date = date(2026, 7, 15)
    ctx = DailyResetContext(
        reset_date=reset_date, scheduler_id="admin_cron", dry_run=True
    )

    assert ctx.reset_date == reset_date
    assert ctx.scheduler_id == "admin_cron"
    assert ctx.dry_run is True
    assert ctx.started_at.tzinfo == UTC
    assert isinstance(ctx.correlation_id, uuid.UUID)


def test_daily_reset_quest_expiration_and_archiving(db_session):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyHunterQuestRepository()
    lifecycle_engine = QuestLifecycleEngine()

    service = DailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=lifecycle_engine,
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
        hunter_quest_repository=repo,
        streak_engine=MagicMock(),
    )

    # 1. Setup User and Quest entities
    user = User(
        username="maintenance_hunter",
        email="maint@levelup.ai",
        hashed_password="fake",
    )
    db_session.add(user)
    db_session.flush()

    quest_expired = Quest(
        title="Expired Quest",
        description="Flee in time.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    quest_active = Quest(
        title="Future Quest",
        description="Plenty of time.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    quest_archive_eligible = Quest(
        title="Completed Long Ago",
        description="Done.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    quest_recent_reward = Quest(
        title="Completed Recently",
        description="Keep visible.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    db_session.add_all(
        [
            quest_expired,
            quest_active,
            quest_archive_eligible,
            quest_recent_reward,
        ]
    )
    db_session.flush()

    # 2. Add HunterQuests with varying thresholds
    hq_expired = HunterQuest(
        hunter_id=user.id,
        quest_id=quest_expired.id,
        status=QuestStatus.ACCEPTED,
        current_progress=0,
        target_progress=1,
        completion_percentage=0.0,
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
    )
    hq_future = HunterQuest(
        hunter_id=user.id,
        quest_id=quest_active.id,
        status=QuestStatus.ACCEPTED,
        current_progress=0,
        target_progress=1,
        completion_percentage=0.0,
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    hq_archive_eligible = HunterQuest(
        hunter_id=user.id,
        quest_id=quest_archive_eligible.id,
        status=QuestStatus.REWARDED,
        current_progress=1,
        target_progress=1,
        completion_percentage=100.0,
        expires_at=datetime.now(timezone.utc),
        last_updated=datetime.now(timezone.utc) - timedelta(days=31),
    )
    hq_recent_reward = HunterQuest(
        hunter_id=user.id,
        quest_id=quest_recent_reward.id,
        status=QuestStatus.REWARDED,
        current_progress=1,
        target_progress=1,
        completion_percentage=100.0,
        expires_at=datetime.now(timezone.utc),
        last_updated=datetime.now(timezone.utc) - timedelta(days=5),
    )

    db_session.add_all(
        [
            hq_expired,
            hq_future,
            hq_archive_eligible,
            hq_recent_reward,
        ]
    )
    db_session.commit()

    # Run Daily Reset
    reset_date = date(2026, 7, 15)
    result = service.run(reset_date=reset_date, archive_after_days=30)

    assert result.success is True
    assert result.statistics.quests_expired == 1
    assert result.statistics.quests_archived == 1

    # Reload entities and assert status shifts
    db_session.expire_all()
    q_exp = db_session.get(HunterQuest, hq_expired.id)
    q_fut = db_session.get(HunterQuest, hq_future.id)
    q_arch = db_session.get(HunterQuest, hq_archive_eligible.id)
    q_recent = db_session.get(HunterQuest, hq_recent_reward.id)

    assert q_exp.status == QuestStatus.FAILED
    assert q_fut.status == QuestStatus.ACCEPTED
    assert q_arch.status == QuestStatus.ARCHIVED
    assert q_recent.status == QuestStatus.REWARDED

    # Assert event propagation and correlation id inclusion
    assert len(result.events) >= 3
    event_types = [e.event_type for e in result.events]
    assert EventType.QUEST_FAILED in event_types
    assert EventType.QUEST_ARCHIVED in event_types
    assert EventType.DAILY_RESET_COMPLETED in event_types

    for event in result.events:
        assert "correlation_id" in event.data

    # 3. Idempotency execution test: Running reset again shouldn't process them again
    result_second = service.run(reset_date=reset_date, archive_after_days=30)
    assert result_second.success is True
    assert result_second.statistics.quests_expired == 0
    assert result_second.statistics.quests_archived == 0
