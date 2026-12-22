import logging

from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.engines import evaluate_rules

logger = logging.getLogger(__name__)


def handle_achievement_check_event(db: Session, event: DomainEvent) -> None:
    """
    Subscribes to stats or level changes to trigger achievement rule evaluation.
    """
    unlocked_names = evaluate_rules(db=db, user_id=event.user_id)
    for name in unlocked_names:
        logger.info(f"Hunter {event.user_id} unlocked achievement: {name}")
        
        # Publish achievement unlocked event
        unlock_event = DomainEvent(
            event_type=EventType.ACHIEVEMENT_UNLOCKED,
            user_id=event.user_id,
            source="AchievementEngine",
            data={"achievement_name": name}
        )
        event_bus.publish(db, unlock_event)


def register_achievement_subscriber() -> None:
    event_bus.subscribe(EventType.LEVEL_UP, handle_achievement_check_event)
    event_bus.subscribe(EventType.STATS_UPDATED, handle_achievement_check_event)
