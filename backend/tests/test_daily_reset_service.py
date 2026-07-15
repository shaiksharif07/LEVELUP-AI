import uuid
from datetime import UTC, date
from unittest.mock import MagicMock

import pytest

from app.core.events.base_event import SYSTEM_USER_ID, DailyResetCompletedEvent
from app.core.events.event_types import EventType
from app.services.daily_reset_service import (
    DailyResetContext,
    DailyResetResult,
    DailyResetService,
    DailyResetStatistics,
)


class InstrumentededDailyResetService(DailyResetService):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stages_called = []

    def _expire_active_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("expire_quests")
        stats.quests_expired = 5

    def _archive_failed_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("archive_failed")

    def _generate_daily_quests(
        self, ctx: DailyResetContext, stats: DailyResetStatistics
    ) -> None:
        self.stages_called.append("generate_quests")
        stats.quests_generated = 12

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

    service = DailyResetService(
        uow=uow,
        quest_generation_engine=quest_gen,
        quest_lifecycle_engine=quest_lifecycle,
        timeline_service=timeline,
        notification_service=notification,
    )

    assert service.uow is uow
    assert service.quest_generation_engine is quest_gen
    assert service.quest_lifecycle_engine is quest_lifecycle
    assert service.timeline_service is timeline
    assert service.notification_service is notification


def test_daily_reset_service_pipeline_execution():
    uow = MagicMock()
    # Mock context manager behavior of unit of work
    uow.__enter__.return_value = uow
    uow.__exit__.return_value = False

    service = InstrumentededDailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=MagicMock(),
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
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

    # Verify stats
    assert result.statistics.quests_expired == 5
    assert result.statistics.quests_generated == 12
    assert result.statistics.users_processed == 42
    assert result.statistics.streaks_updated == 42
    assert result.statistics.notifications_created == 3

    # Verify stage timings dictionary keys
    for stage_name in expected_order:
        assert stage_name in result.stage_timings
        assert result.stage_timings[stage_name] >= 0.0


def test_daily_reset_completed_event_structure():
    uow = MagicMock()
    uow.__enter__.return_value = uow
    uow.__exit__.return_value = False

    service = InstrumentededDailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=MagicMock(),
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
    )

    reset_date = date(2026, 7, 15)
    result = service.run(reset_date=reset_date)

    assert len(result.events) == 1
    event = result.events[0]

    assert isinstance(event, DailyResetCompletedEvent)
    assert event.event_type == EventType.DAILY_RESET_COMPLETED
    assert event.user_id == SYSTEM_USER_ID
    assert event.source == "DailyResetService"
    assert event.data["reset_date"] == "2026-07-15"
    assert event.data["users_processed"] == 42
    assert event.data["quests_generated"] == 12
    assert event.data["quests_expired"] == 5
    assert event.data["duration_ms"] == result.duration_ms


def test_daily_reset_service_rollback_on_failure():
    uow = MagicMock()
    uow.__enter__.return_value = uow
    uow.__exit__.return_value = False

    class FailingDailyResetService(InstrumentededDailyResetService):
        def _archive_failed_quests(
            self, ctx: DailyResetContext, stats: DailyResetStatistics
        ) -> None:
            raise ValueError("Stale quest archiving failed")

    service = FailingDailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=MagicMock(),
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
    )

    reset_date = date(2026, 7, 15)
    with pytest.raises(ValueError, match="Stale quest archiving failed"):
        service.run(reset_date=reset_date)

    # Enterprise rollback: __exit__ was called with exception, propagating it up
    assert uow.__exit__.called is True
    # Verify exception args passed to exit were exception type and value
    args, _ = uow.__exit__.call_args
    assert args[0] is ValueError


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
