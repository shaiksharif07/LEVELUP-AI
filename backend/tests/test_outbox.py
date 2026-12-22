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

    assert stats == {
        "claimed": 1,
        "published": 1,
        "retried": 0,
        "failed": 0,
        "reaped_retried": 0,
        "reaped_failed": 0,
    }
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

    assert stats1 == {
        "claimed": 1,
        "published": 0,
        "retried": 1,
        "failed": 0,
        "reaped_retried": 0,
        "reaped_failed": 0,
    }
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

    assert stats2 == {
        "claimed": 1,
        "published": 0,
        "retried": 0,
        "failed": 1,
        "reaped_retried": 0,
        "reaped_failed": 0,
    }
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


def test_outbox_reap_expired_lease_requeues_with_backoff_and_ignores_active_and_published(
    db_session: Session,
):
    repo = OutboxRepository()
    base_time = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    # Expired PROCESSING lease with remaining attempts -> PENDING with backoff
    expired = repo.enqueue(
        db_session,
        DomainEvent(EventType.XP_EARNED, uuid.uuid4(), "lease_test", {"kind": "expired"}),
        max_attempts=3,
        available_at=base_time - timedelta(minutes=2),
    )
    expired.status = OutboxStatus.PROCESSING
    expired.attempts = 1
    expired.locked_by = "crashed-worker"
    expired.locked_at = base_time - timedelta(minutes=2)
    expired.lease_expires_at = base_time - timedelta(seconds=5)

    # Active PROCESSING lease -> must NOT be reclaimed
    active = repo.enqueue(
        db_session,
        DomainEvent(EventType.XP_EARNED, uuid.uuid4(), "lease_test", {"kind": "active"}),
        max_attempts=3,
        available_at=base_time - timedelta(minutes=1),
    )
    active.status = OutboxStatus.PROCESSING
    active.attempts = 1
    active.locked_by = "healthy-worker"
    active.locked_at = base_time - timedelta(seconds=10)
    active.lease_expires_at = base_time + timedelta(seconds=50)

    # PUBLISHED row with past lease_expires_at -> must NEVER be reclaimed
    published = repo.enqueue(
        db_session,
        DomainEvent(EventType.XP_EARNED, uuid.uuid4(), "lease_test", {"kind": "published"}),
        max_attempts=3,
        available_at=base_time - timedelta(minutes=5),
    )
    published.status = OutboxStatus.PUBLISHED
    published.attempts = 1
    published.published_at = base_time - timedelta(minutes=4)
    published.lease_expires_at = base_time - timedelta(minutes=3)

    db_session.commit()

    reaped = repo.reap_expired_leases(db_session, base_backoff_seconds=10, now=base_time)
    db_session.commit()

    assert reaped == {"reaped_retried": 1, "reaped_failed": 0}

    db_session.refresh(expired)
    db_session.refresh(active)
    db_session.refresh(published)

    assert expired.status == OutboxStatus.PENDING
    assert expired.locked_by is None
    assert expired.locked_at is None
    assert expired.lease_expires_at is None
    assert expired.last_error == "Processing lease expired; reclaimed for retry."

    assert active.status == OutboxStatus.PROCESSING
    assert active.locked_by == "healthy-worker"

    assert published.status == OutboxStatus.PUBLISHED
    assert published.published_at is not None


def test_outbox_reap_expired_lease_marks_failed_when_max_attempts_exhausted(
    db_session: Session,
):
    repo = OutboxRepository()
    base_time = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    exhausted = repo.enqueue(
        db_session,
        DomainEvent(EventType.LEVEL_UP, uuid.uuid4(), "exhausted_test", {"level": 2}),
        max_attempts=2,
        available_at=base_time - timedelta(minutes=2),
    )
    exhausted.status = OutboxStatus.PROCESSING
    exhausted.attempts = 2
    exhausted.locked_by = "dead-worker"
    exhausted.locked_at = base_time - timedelta(minutes=2)
    exhausted.lease_expires_at = base_time - timedelta(seconds=1)
    db_session.commit()

    reaped = repo.reap_expired_leases(db_session, base_backoff_seconds=10, now=base_time)
    db_session.commit()

    assert reaped == {"reaped_retried": 0, "reaped_failed": 1}
    db_session.refresh(exhausted)
    assert exhausted.status == OutboxStatus.FAILED
    assert exhausted.locked_by is None
    assert exhausted.lease_expires_at is None
    assert exhausted.last_error == "Processing lease expired after max attempts."


def test_outbox_worker_crash_recovery_end_to_end(db_session: Session):
    """Simulate worker-a crashing mid-processing; worker-b reaps and publishes after backoff."""
    repo = OutboxRepository()
    base_time = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    user_id = uuid.uuid4()

    repo.enqueue(
        db_session,
        DomainEvent(EventType.GOLD_GRANTED, user_id, "crash_test", {"amount": 75}),
        max_attempts=3,
        available_at=base_time,
    )
    db_session.commit()

    # Worker A claims the event with a 10s lease and crashes before publishing
    claimed = repo.claim_pending_batch(
        db_session, limit=10, now=base_time, worker_id="worker-a", lease_seconds=10
    )
    db_session.commit()
    assert len(claimed) == 1
    event_id = claimed[0].id
    assert claimed[0].locked_by == "worker-a"

    worker_b = OutboxRelayService(
        repository=repo, base_backoff_seconds=5, lease_seconds=30, worker_id="worker-b"
    )

    # Before lease expires: worker-b does nothing
    early = worker_b.process_batch(db_session, now=base_time + timedelta(seconds=5))
    assert early["claimed"] == 0
    assert early["reaped_retried"] == 0

    # At expiry (t+11s): worker-b reaps back to PENDING with 5s backoff
    reap_pass = worker_b.process_batch(db_session, now=base_time + timedelta(seconds=11))
    assert reap_pass["reaped_retried"] == 1
    assert reap_pass["claimed"] == 0

    # After backoff (t+17s): worker-b claims and publishes
    published: list[DomainEvent] = []
    with patch(
        "app.services.outbox_relay_service.event_bus.publish",
        side_effect=lambda _db, evt: published.append(evt),
    ):
        recover_pass = worker_b.process_batch(
            db_session, now=base_time + timedelta(seconds=17)
        )

    assert recover_pass["claimed"] == 1
    assert recover_pass["published"] == 1
    assert len(published) == 1
    assert published[0].data["amount"] == 75

    final_row = db_session.get(OutboxEvent, event_id)
    assert final_row is not None
    assert final_row.status == OutboxStatus.PUBLISHED
    assert final_row.attempts == 2
    assert final_row.locked_by is None
    assert final_row.lease_expires_at is None


def test_outbox_fencing_prevents_stale_worker_overwrite(db_session: Session):
    """A slow worker whose lease was reclaimed cannot overwrite the new owner's state."""
    repo = OutboxRepository()
    base_time = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)

    record = repo.enqueue(
        db_session,
        DomainEvent(EventType.XP_EARNED, uuid.uuid4(), "fence_test", {"amount": 10}),
        max_attempts=3,
        available_at=base_time,
    )
    db_session.commit()

    claimed = repo.claim_pending_batch(
        db_session, limit=1, now=base_time, worker_id="slow-worker", lease_seconds=5
    )
    db_session.commit()
    assert claimed[0].locked_by == "slow-worker"

    # Lease expires and reaper releases it to PENDING
    repo.reap_expired_leases(db_session, base_backoff_seconds=1, now=base_time + timedelta(seconds=6))
    db_session.commit()

    # Worker B reclaims the event
    reclaimed = repo.claim_pending_batch(
        db_session,
        limit=1,
        now=base_time + timedelta(seconds=8),
        worker_id="fast-worker",
        lease_seconds=30,
    )
    db_session.commit()
    assert reclaimed[0].locked_by == "fast-worker"

    # Slow worker tries to mark_published or mark_retry_or_failed -> fenced out
    assert repo.mark_published(db_session, record, worker_id="slow-worker") is False
    assert (
        repo.mark_retry_or_failed(db_session, record, "stale err", worker_id="slow-worker")
        is None
    )
    db_session.commit()

    refreshed = db_session.get(OutboxEvent, record.id)
    assert refreshed is not None
    assert refreshed.status == OutboxStatus.PROCESSING
    assert refreshed.locked_by == "fast-worker"
