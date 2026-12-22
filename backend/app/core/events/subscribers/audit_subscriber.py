import logging

from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.models.user import AuditLog

logger = logging.getLogger(__name__)


def handle_audit_events(db: Session, event: DomainEvent) -> None:
    """
    Subscribes to progression events to generate security and analytical audit log entries.
    """
    details = f"Domain Event '{event.event_type.value}' triggered from source '{event.source}'."
    if event.data:
        details += f" Metadata: {str(event.data)}"

    audit = AuditLog(
        user_id=event.user_id,
        event_type=event.event_type.value.upper(),
        details=details[:255],  # Truncate to match column limit
    )
    db.add(audit)
    db.flush()
    logger.info(f"Audit log generated for user {event.user_id}: '{event.event_type.value}'")


def register_audit_subscriber() -> None:
    event_bus.subscribe(EventType.LEVEL_UP, handle_audit_events)
    event_bus.subscribe(EventType.ACHIEVEMENT_UNLOCKED, handle_audit_events)
    event_bus.subscribe(EventType.RANK_UP, handle_audit_events)
    event_bus.subscribe(EventType.STATS_UPDATED, handle_audit_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_STARTED, handle_audit_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_COMPLETED, handle_audit_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_FAILED, handle_audit_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_REWARDED, handle_audit_events)
