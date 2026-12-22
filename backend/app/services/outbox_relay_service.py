"""Relay service that drains persisted outbox_events through the single EventBus (ADR-015)."""

import logging
from datetime import datetime, timezone
from typing import Dict

from sqlalchemy.orm import Session

from app.core.events.base_event import SYSTEM_USER_ID, DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.models.outbox import OutboxEvent, OutboxStatus
from app.repositories.outbox_repository import OutboxRepository

logger = logging.getLogger(__name__)


class OutboxRelayService:
    """Claims due outbox rows and dispatches them through ``app.core.events.event_bus``."""

    def __init__(
        self,
        repository: OutboxRepository | None = None,
        base_backoff_seconds: int = 5,
    ) -> None:
        self.repository = repository or OutboxRepository()
        self.base_backoff_seconds = base_backoff_seconds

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
        """Claim a batch, release row locks immediately, and publish each event atomically."""
        current_time = now or datetime.now(timezone.utc)
        records = self.repository.claim_pending_batch(
            db, limit=batch_size, now=current_time
        )
        record_ids = [record.id for record in records]
        if not record_ids:
            return {"claimed": 0, "published": 0, "retried": 0, "failed": 0}

        # Commit PROCESSING claim so SKIP LOCKED row locks are released promptly
        db.commit()

        stats = {
            "claimed": len(record_ids),
            "published": 0,
            "retried": 0,
            "failed": 0,
        }

        for record_id in record_ids:
            record = db.get(OutboxEvent, record_id)
            if record is None or record.status != OutboxStatus.PROCESSING:
                continue

            try:
                event = self.reconstruct_event(record)
                event_bus.publish(db, event)
                self.repository.mark_published(db, record, now=current_time)
                db.commit()
                stats["published"] += 1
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
                    )
                    db.commit()
                    if new_status == OutboxStatus.FAILED:
                        stats["failed"] += 1
                    else:
                        stats["retried"] += 1

        return stats
