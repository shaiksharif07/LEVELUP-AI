"""Relay service that drains persisted outbox_events through the single EventBus (ADR-015)."""

import logging
import os
import socket
import uuid
from datetime import datetime, timezone
from typing import Dict

from sqlalchemy.orm import Session

from app.core.events.base_event import SYSTEM_USER_ID, DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.models.outbox import OutboxEvent, OutboxStatus
from app.repositories.outbox_repository import OutboxRepository

logger = logging.getLogger(__name__)


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"[:100]


class OutboxRelayService:
    """Claims due outbox rows, reaps expired leases, and dispatches via ``event_bus``."""

    def __init__(
        self,
        repository: OutboxRepository | None = None,
        base_backoff_seconds: int = 5,
        lease_seconds: int = 60,
        worker_id: str | None = None,
    ) -> None:
        self.repository = repository or OutboxRepository()
        self.base_backoff_seconds = base_backoff_seconds
        self.lease_seconds = max(1, lease_seconds)
        self.worker_id = (worker_id or default_worker_id())[:100]

    @staticmethod
    def reconstruct_event(record: OutboxEvent) -> DomainEvent:
        """Rebuild a typed DomainEvent with ``outbox_event_id`` for idempotent consumers."""
        event_type = EventType(record.event_type)
        payload = dict(record.payload or {})
        payload["outbox_event_id"] = str(record.id)
        return DomainEvent(
            event_type=event_type,
            user_id=record.user_id or SYSTEM_USER_ID,
            source=record.source,
            data=payload,
        )

    def process_batch(
        self,
        db: Session,
        batch_size: int = 50,
        now: datetime | None = None,
    ) -> Dict[str, int]:
        """Reap expired leases, claim due PENDING rows with a lease, and publish atomically."""
        current_time = now or datetime.now(timezone.utc)
        stats = {
            "claimed": 0,
            "published": 0,
            "retried": 0,
            "failed": 0,
            "reaped_retried": 0,
            "reaped_failed": 0,
        }

        reaped = self.repository.reap_expired_leases(
            db,
            limit=batch_size,
            base_backoff_seconds=self.base_backoff_seconds,
            now=current_time,
        )
        stats["reaped_retried"] = reaped["reaped_retried"]
        stats["reaped_failed"] = reaped["reaped_failed"]
        if stats["reaped_retried"] or stats["reaped_failed"]:
            db.commit()

        records = self.repository.claim_pending_batch(
            db,
            limit=batch_size,
            now=current_time,
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
        )
        record_ids = [record.id for record in records]
        if not record_ids:
            return stats

        # Commit PROCESSING claim + lease so SKIP LOCKED row locks release promptly
        db.commit()
        stats["claimed"] = len(record_ids)

        for record_id in record_ids:
            record = db.get(OutboxEvent, record_id)
            if (
                record is None
                or record.status != OutboxStatus.PROCESSING
                or record.locked_by != self.worker_id
            ):
                continue

            try:
                event = self.reconstruct_event(record)
                event_bus.publish(db, event)
                updated = self.repository.mark_published(
                    db, record, now=current_time, worker_id=self.worker_id
                )
                if updated:
                    db.commit()
                    stats["published"] += 1
                else:
                    # Another worker reclaimed the expired lease while we were executing
                    db.rollback()
                    logger.warning(
                        "Outbox lease lost before publish commit for event id=%s worker=%s",
                        record_id,
                        self.worker_id,
                    )
            except Exception as exc:
                # Roll back any partial subscriber writes before recording retry/failure state
                db.rollback()
                logger.exception(
                    "Outbox dispatch failed for event id=%s type=%s (attempt %s)",
                    record_id,
                    record.event_type,
                    record.attempts,
                )
                reloaded = db.get(OutboxEvent, record_id)
                if reloaded is not None:
                    new_status = self.repository.mark_retry_or_failed(
                        db,
                        reloaded,
                        exc,
                        base_backoff_seconds=self.base_backoff_seconds,
                        now=current_time,
                        worker_id=self.worker_id,
                    )
                    if new_status is not None:
                        db.commit()
                        if new_status == OutboxStatus.FAILED:
                            stats["failed"] += 1
                        else:
                            stats["retried"] += 1
                    else:
                        db.rollback()

        return stats
