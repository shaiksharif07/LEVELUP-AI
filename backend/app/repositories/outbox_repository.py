"""Repository for persisting and claiming Transactional Outbox events (ADR-015)."""

import uuid
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.models.outbox import OutboxEvent, OutboxStatus

_MAX_ERROR_LENGTH = 500
_MAX_BACKOFF_SECONDS = 3600


def serialize_outbox_value(value: Any) -> Any:
    """Recursively convert domain payload values to JSON-serializable primitives."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return serialize_outbox_value(value.value)
    if isinstance(value, dict):
        return {str(k): serialize_outbox_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [serialize_outbox_value(v) for v in value]
    return str(value)


class OutboxRepository:
    """SQLAlchemy repository for ``outbox_events`` using SKIP LOCKED on PostgreSQL."""

    def enqueue(
        self,
        db: Session,
        event: DomainEvent,
        max_attempts: int = 5,
        available_at: datetime | None = None,
    ) -> OutboxEvent:
        """Stage an OutboxEvent row inside the caller's active transaction."""
        now = available_at or datetime.now(timezone.utc)
        event_type_val = (
            event.event_type.value
            if isinstance(event.event_type, Enum)
            else str(event.event_type)
        )
        raw_payload = event.data if isinstance(event.data, dict) else {}
        record = OutboxEvent(
            event_type=str(event_type_val),
            user_id=event.user_id,
            source=str(getattr(event, "source", "unknown") or "unknown")[:100],
            payload=serialize_outbox_value(raw_payload),
            status=OutboxStatus.PENDING,
            attempts=0,
            max_attempts=max(1, max_attempts),
            available_at=now,
        )
        db.add(record)
        return record

    def claim_pending_batch(
        self,
        db: Session,
        limit: int = 50,
        now: datetime | None = None,
    ) -> List[OutboxEvent]:
        """Claim up to ``limit`` due PENDING events; uses SKIP LOCKED on PostgreSQL."""
        current_time = now or datetime.now(timezone.utc)
        stmt = (
            select(OutboxEvent)
            .where(
                OutboxEvent.status == OutboxStatus.PENDING,
                OutboxEvent.available_at <= current_time,
            )
            .order_by(OutboxEvent.available_at.asc(), OutboxEvent.created_at.asc())
            .limit(max(1, limit))
        )
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)

        records = list(db.execute(stmt).scalars().all())
        for record in records:
            record.status = OutboxStatus.PROCESSING
            record.attempts += 1
        if records:
            db.flush()
        return records

    def mark_published(
        self,
        db: Session,
        record: OutboxEvent,
        now: datetime | None = None,
    ) -> None:
        record.status = OutboxStatus.PUBLISHED
        record.published_at = now or datetime.now(timezone.utc)
        record.last_error = None
        db.flush()

    def mark_retry_or_failed(
        self,
        db: Session,
        record: OutboxEvent,
        error: Exception | str,
        base_backoff_seconds: int = 5,
        now: datetime | None = None,
    ) -> OutboxStatus:
        """Schedule exponential backoff retry or mark FAILED when max_attempts is reached."""
        current_time = now or datetime.now(timezone.utc)
        message = str(error)[:_MAX_ERROR_LENGTH]
        record.last_error = message

        if record.attempts >= record.max_attempts:
            record.status = OutboxStatus.FAILED
        else:
            delay = min(
                base_backoff_seconds * (2 ** max(0, record.attempts - 1)),
                _MAX_BACKOFF_SECONDS,
            )
            record.status = OutboxStatus.PENDING
            record.available_at = current_time + timedelta(seconds=delay)

        db.flush()
        return record.status

    def count_by_status(self, db: Session) -> Dict[str, int]:
        rows = db.execute(
            select(OutboxEvent.status, func.count(OutboxEvent.id)).group_by(
                OutboxEvent.status
            )
        ).all()
        return {
            (status.value if isinstance(status, Enum) else str(status)): int(count)
            for status, count in rows
        }
