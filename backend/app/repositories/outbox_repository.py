"""Repository for persisting and claiming Transactional Outbox events (ADR-015)."""

import uuid
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select, update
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
        worker_id: str | None = None,
        lease_seconds: int = 60,
    ) -> List[OutboxEvent]:
        """Claim up to ``limit`` due PENDING events with a lease; uses SKIP LOCKED on PostgreSQL."""
        current_time = now or datetime.now(timezone.utc)
        lease_deadline = current_time + timedelta(seconds=max(1, lease_seconds))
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
        owner = worker_id[:100] if worker_id else None
        for record in records:
            record.status = OutboxStatus.PROCESSING
            record.attempts += 1
            record.locked_by = owner
            record.locked_at = current_time
            record.lease_expires_at = lease_deadline
        if records:
            db.flush()
        return records

    def reap_expired_leases(
        self,
        db: Session,
        limit: int = 100,
        base_backoff_seconds: int = 5,
        now: datetime | None = None,
    ) -> Dict[str, int]:
        """Reclaim PROCESSING events whose lease has expired; uses SKIP LOCKED on PostgreSQL."""
        current_time = now or datetime.now(timezone.utc)
        stmt = (
            select(OutboxEvent)
            .where(
                OutboxEvent.status == OutboxStatus.PROCESSING,
                OutboxEvent.lease_expires_at.is_not(None),
                OutboxEvent.lease_expires_at <= current_time,
            )
            .order_by(OutboxEvent.lease_expires_at.asc(), OutboxEvent.created_at.asc())
            .limit(max(1, limit))
        )
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)

        records = list(db.execute(stmt).scalars().all())
        reaped = {"reaped_retried": 0, "reaped_failed": 0}
        for record in records:
            record.locked_by = None
            record.locked_at = None
            record.lease_expires_at = None
            if record.attempts >= record.max_attempts:
                record.status = OutboxStatus.FAILED
                record.last_error = "Processing lease expired after max attempts."
                reaped["reaped_failed"] += 1
            else:
                delay = min(
                    base_backoff_seconds * (2 ** max(0, record.attempts - 1)),
                    _MAX_BACKOFF_SECONDS,
                )
                record.status = OutboxStatus.PENDING
                record.available_at = current_time + timedelta(seconds=delay)
                record.last_error = "Processing lease expired; reclaimed for retry."
                reaped["reaped_retried"] += 1
        if records:
            db.flush()
        return reaped

    def mark_published(
        self,
        db: Session,
        record: OutboxEvent,
        now: datetime | None = None,
        worker_id: str | None = None,
    ) -> bool:
        """Transition PROCESSING -> PUBLISHED, fenced by ``worker_id`` when provided."""
        published_at = now or datetime.now(timezone.utc)
        if worker_id is not None:
            stmt = (
                update(OutboxEvent)
                .where(
                    OutboxEvent.id == record.id,
                    OutboxEvent.status == OutboxStatus.PROCESSING,
                    OutboxEvent.locked_by == worker_id[:100],
                )
                .values(
                    status=OutboxStatus.PUBLISHED,
                    published_at=published_at,
                    last_error=None,
                    locked_by=None,
                    locked_at=None,
                    lease_expires_at=None,
                )
            )
            result = db.execute(stmt)
            db.flush()
            return bool(result.rowcount)  # type: ignore[attr-defined]

        record.status = OutboxStatus.PUBLISHED
        record.published_at = published_at
        record.last_error = None
        record.locked_by = None
        record.locked_at = None
        record.lease_expires_at = None
        db.flush()
        return True

    def mark_retry_or_failed(
        self,
        db: Session,
        record: OutboxEvent,
        error: Exception | str,
        base_backoff_seconds: int = 5,
        now: datetime | None = None,
        worker_id: str | None = None,
    ) -> OutboxStatus | None:
        """Schedule backoff retry or mark FAILED when max_attempts is reached (fenced)."""
        current_time = now or datetime.now(timezone.utc)
        message = str(error)[:_MAX_ERROR_LENGTH]

        if record.attempts >= record.max_attempts:
            next_status = OutboxStatus.FAILED
            next_available = record.available_at
        else:
            delay = min(
                base_backoff_seconds * (2 ** max(0, record.attempts - 1)),
                _MAX_BACKOFF_SECONDS,
            )
            next_status = OutboxStatus.PENDING
            next_available = current_time + timedelta(seconds=delay)

        if worker_id is not None:
            stmt = (
                update(OutboxEvent)
                .where(
                    OutboxEvent.id == record.id,
                    OutboxEvent.status == OutboxStatus.PROCESSING,
                    OutboxEvent.locked_by == worker_id[:100],
                )
                .values(
                    status=next_status,
                    available_at=next_available,
                    last_error=message,
                    locked_by=None,
                    locked_at=None,
                    lease_expires_at=None,
                )
            )
            result = db.execute(stmt)
            db.flush()
            return next_status if bool(result.rowcount) else None  # type: ignore[attr-defined]

        record.last_error = message
        record.status = next_status
        record.available_at = next_available
        record.locked_by = None
        record.locked_at = None
        record.lease_expires_at = None
        db.flush()
        return next_status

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

    def get_summary(
        self, db: Session, now: datetime | None = None
    ) -> Dict[str, int]:
        """Return safe operational counts for outbox observability endpoints."""
        current_time = now or datetime.now(timezone.utc)
        counts = self.count_by_status(db)
        expired_leases = int(
            db.execute(
                select(func.count(OutboxEvent.id)).where(
                    OutboxEvent.status == OutboxStatus.PROCESSING,
                    OutboxEvent.lease_expires_at.is_not(None),
                    OutboxEvent.lease_expires_at <= current_time,
                )
            ).scalar()
            or 0
        )
        retriable_pending = int(
            db.execute(
                select(func.count(OutboxEvent.id)).where(
                    OutboxEvent.status == OutboxStatus.PENDING,
                    OutboxEvent.attempts > 0,
                )
            ).scalar()
            or 0
        )
        pending = counts.get(OutboxStatus.PENDING.value, 0)
        processing = counts.get(OutboxStatus.PROCESSING.value, 0)
        published = counts.get(OutboxStatus.PUBLISHED.value, 0)
        failed = counts.get(OutboxStatus.FAILED.value, 0)
        return {
            "total": pending + processing + published + failed,
            "pending": pending,
            "processing": processing,
            "published": published,
            "failed": failed,
            "expired_leases": expired_leases,
            "retriable_pending": retriable_pending,
        }

    def list_events(
        self,
        db: Session,
        status: Optional[OutboxStatus] = None,
        event_type: Optional[str] = None,
        expired_only: bool = False,
        offset: int = 0,
        limit: int = 20,
        now: datetime | None = None,
    ) -> Tuple[List[OutboxEvent], int]:
        """List outbox rows with safe filtering and pagination."""
        current_time = now or datetime.now(timezone.utc)
        filters = []
        if status is not None:
            filters.append(OutboxEvent.status == status)
        if event_type:
            filters.append(OutboxEvent.event_type == event_type)
        if expired_only:
            filters.append(OutboxEvent.status == OutboxStatus.PROCESSING)
            filters.append(OutboxEvent.lease_expires_at.is_not(None))
            filters.append(OutboxEvent.lease_expires_at <= current_time)

        total = int(
            db.execute(select(func.count(OutboxEvent.id)).where(*filters)).scalar() or 0
        )
        rows = list(
            db.execute(
                select(OutboxEvent)
                .where(*filters)
                .order_by(OutboxEvent.created_at.desc(), OutboxEvent.id.desc())
                .offset(max(0, offset))
                .limit(max(1, limit))
            )
            .scalars()
            .all()
        )
        return rows, total
