"""Unit and integration tests for the Transactional Outbox Pattern (ADR-015)."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.outbox import OutboxEvent, OutboxStatus
from app.models.user import User
from app.repositories.outbox_repository import OutboxRepository, serialize_outbox_value
from app.scheduler.bootstrap import SchedulerBootstrap
from app.services.outbox_relay_service import OutboxRelayService


def test_serialize_outbox_value_handles_domain_types():
    sample_id = uuid.uuid4()
    ts = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    raw = {
        "id": sample_id,
        "at": ts,
        "event": EventType.XP_EARNED,
        "nested": [{"nums": (1, 2)}],
    }
    encoded = serialize_outbox_value(raw)
    assert encoded == {
        "id": str(sample_id),
        "at": ts.isoformat(),
        "event": "xp_earned",
        "nested": [{"nums": [1, 2]}],
    }


def test_uow_outbox_persists_state_and_event_atomically(db_session: Session):
    suffix = uuid.uuid4().hex[:8]
    uow = SQLAlchemyUnitOfWork(db_session, use_outbox=True)

    user = User(
        username=f"outbox_{suffix}",
        email=f"outbox_{suffix}@levelup.ai",
        hashed_password="hashed_password",
    )
    db_session.add(user)
    db_session.flush()

    uow.collect_event(
        DomainEvent(
            event_type=EventType.XP_EARNED,
            user_id=user.id,
            source="OutboxUnitTest",
            data={"amount": 250, "ref_id": user.id},
        )
    )

    with patch("app.core.unit_of_work.event_bus.publish") as mock_publish:
        uow.commit()
        mock_publish.assert_not_called()

    persisted_user = db_session.get(User, user.id)
    assert persisted_user is not None

    events = (
        db_session.execute(select(OutboxEvent).where(OutboxEvent.user_id == user.id))
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].event_type == EventType.XP_EARNED.value
    assert events[0].status == OutboxStatus.PENDING
    assert events[0].payload == {"amount": 250, "ref_id": str(user.id)}


def test_uow_outbox_rollback_discards_staged_events(db_session: Session):
    user_id = uuid.uuid4()
    uow = SQLAlchemyUnitOfWork(db_session, use_outbox=True)
    uow.collect_event(
        DomainEvent(
            event_type=EventType.GOLD_GRANTED,
            user_id=user_id,
            source="OutboxRollbackTest",
            data={"amount": 100},
        )
    )
    uow.rollback()

    events = (
        db_session.execute(select(OutboxEvent).where(OutboxEvent.user_id == user_id))
        .scalars()
        .all()
    )
    assert events == []


def test_outbox_relay_publishes_and_injects_outbox_event_id(db_session: Session):
    user_id = uuid.uuid4()
    uow = SQLAlchemyUnitOfWork(db_session, use_outbox=True)
    uow.collect_event(
        DomainEvent(
            event_type=EventType.LEVEL_UP,
            user_id=user_id,
            source="RelayHappyPath",
            data={"new_level": 5},
        )
    )
    uow.commit()

    received: list[DomainEvent] = []

    def _capture(_db: Session, event: DomainEvent) -> None:
        received.append(event)

    relay = OutboxRelayService()
    with patch("app.services.outbox_relay_service.event_bus.publish", side_effect=_capture):
        stats = relay.process_batch(db_session, batch_size=10)

    assert stats == {"claimed": 1, "published": 1, "retried": 0, "failed": 0}
    assert len(received) == 1
    assert received[0].event_type == EventType.LEVEL_UP
    assert received[0].user_id == user_id
    assert received[0].data["new_level"] == 5
    assert "outbox_event_id" in received[0].data

    row = db_session.execute(
        select(OutboxEvent).where(OutboxEvent.user_id == user_id)
    ).scalar_one()
    assert row.status == OutboxStatus.PUBLISHED
    assert row.attempts == 1
    assert row.published_at is not None
    assert row.last_error is None


def test_outbox_relay_retries_with_backoff_then_marks_failed(db_session: Session):
    repo = OutboxRepository()
    user_id = uuid.uuid4()
    base_time = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    event = DomainEvent(
        event_type=EventType.ACHIEVEMENT_UNLOCKED,
        user_id=user_id,
        source="RelayRetryTest",
        data={"achievement": "first_blood"},
    )
    record = repo.enqueue(db_session, event, max_attempts=2, available_at=base_time)
    db_session.commit()
    record_id = record.id

    relay = OutboxRelayService(repository=repo, base_backoff_seconds=10)

    # First attempt fails -> PENDING with 10s backoff
    with patch(
        "app.services.outbox_relay_service.event_bus.publish",
        side_effect=RuntimeError("transient lock"),
    ):
        stats1 = relay.process_batch(db_session, now=base_time)

    assert stats1 == {"claimed": 1, "published": 0, "retried": 1, "failed": 0}
    reloaded = db_session.get(OutboxEvent, record_id)
    assert reloaded is not None
    assert reloaded.status == OutboxStatus.PENDING
    assert reloaded.attempts == 1
    assert reloaded.last_error == "transient lock"

    # Before backoff expires -> nothing claimed
    early_stats = relay.process_batch(db_session, now=base_time + timedelta(seconds=5))
    assert early_stats["claimed"] == 0

    # After backoff expires -> second attempt hits max_attempts=2 -> FAILED
    with patch(
        "app.services.outbox_relay_service.event_bus.publish",
        side_effect=RuntimeError("permanent error " + "x" * 600),
    ):
        stats2 = relay.process_batch(db_session, now=base_time + timedelta(seconds=15))

    assert stats2 == {"claimed": 1, "published": 0, "retried": 0, "failed": 1}
    reloaded_final = db_session.get(OutboxEvent, record_id)
    assert reloaded_final is not None
    assert reloaded_final.status == OutboxStatus.FAILED
    assert reloaded_final.attempts == 2
    assert reloaded_final.last_error is not None
    assert len(reloaded_final.last_error) == 500


def test_outbox_relay_rolls_back_partial_subscriber_writes(db_session: Session):
    suffix = uuid.uuid4().hex[:8]
    user_id = uuid.uuid4()
    repo = OutboxRepository()
    repo.enqueue(
        db_session,
        DomainEvent(
            event_type=EventType.XP_EARNED,
            user_id=user_id,
            source="PartialWriteTest",
            data={"amount": 50},
        ),
        max_attempts=3,
    )
    db_session.commit()

    def _dirty_failing_handler(db: Session, _event: DomainEvent) -> None:
        db.add(
            User(
                username=f"ghost_{suffix}",
                email=f"ghost_{suffix}@levelup.ai",
                hashed_password="x",
            )
        )
        db.flush()
        raise RuntimeError("boom after flush")

    relay = OutboxRelayService(repository=repo)
    with patch(
        "app.services.outbox_relay_service.event_bus.publish",
        side_effect=_dirty_failing_handler,
    ):
        stats = relay.process_batch(db_session)

    assert stats["retried"] == 1
    ghost = db_session.execute(
        select(User).where(User.username == f"ghost_{suffix}")
    ).scalar_one_or_none()
    assert ghost is None


def test_scheduler_bootstrap_registers_outbox_relay_only_when_enabled():
    disabled = SchedulerBootstrap(outbox_enabled=False)
    assert "outbox_relay" not in disabled.scheduler._registered_jobs

    enabled = SchedulerBootstrap(outbox_enabled=True)
    assert "outbox_relay" in enabled.scheduler._registered_jobs
