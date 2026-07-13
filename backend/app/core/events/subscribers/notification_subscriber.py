import logging
from sqlalchemy.orm import Session
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.events.event_bus import event_bus
from app.models.user import Notification

logger = logging.getLogger(__name__)


def handle_notification_events(db: Session, event: DomainEvent) -> None:
    """
    Subscribes to significant milestones to generate System notifications in the database.
    """
    title = "System Window"
    message = ""

    if event.event_type == EventType.LEVEL_UP:
        new_lvl = event.data.get("new_level", 2)
        message = f"Congratulations! You have levelled up. Current Level: {new_lvl}."
    elif event.event_type == EventType.ACHIEVEMENT_UNLOCKED:
        ach_name = event.data.get("achievement_name", "First Step")
        message = f"Achievement unlocked: '{ach_name}'! Reward points have been credited."
    elif event.event_type == EventType.RANK_UP:
        new_rank = event.data.get("new_rank", "D")
        message = f"Hunter rank updated. You have ascended to {new_rank}-Rank!"
    else:
        return

    notify = Notification(
        user_id=event.user_id,
        title=title,
        message=message,
        is_read=False,
    )
    db.add(notify)
    db.flush()
    logger.info(f"Notification generated for user {event.user_id}: '{message}'")


def register_notification_subscriber() -> None:
    event_bus.subscribe(EventType.LEVEL_UP, handle_notification_events)
    event_bus.subscribe(EventType.ACHIEVEMENT_UNLOCKED, handle_notification_events)
    event_bus.subscribe(EventType.RANK_UP, handle_notification_events)
