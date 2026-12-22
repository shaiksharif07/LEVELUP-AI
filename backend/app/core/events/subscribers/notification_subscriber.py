import logging
import uuid

from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.models.dungeon import DungeonRaid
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
        
    elif event.event_type == EventType.DUNGEON_RAID_STARTED:
        title = "Gate Warning"
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                message = f"Warning: Entered {raid.instance.template.rank_requirement.value}-Rank Gate: '{raid.instance.template.title}'."
            else:
                message = "Warning: Entered Gate."
        else:
            message = "Warning: Entered Gate."
            
    elif event.event_type == EventType.DUNGEON_RAID_REWARDED:
        title = "Gate Conquered"
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                message = f"Gate cleared: '{raid.instance.template.title}' boss '{raid.instance.template.boss_name}' defeated."
            else:
                message = "Gate cleared successfully."
        else:
            message = "Gate cleared successfully."

    elif event.event_type == EventType.DUNGEON_RAID_FAILED:
        title = "Gate Escape"
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                message = f"Raid failed: Escape from Gate '{raid.instance.template.title}' executed. Reason: {event.data.get('reason', 'Time Limit Exceeded')}."
            else:
                message = "Raid failed: Gate collapsed."
        else:
            message = "Raid failed: Gate collapsed."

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
    event_bus.subscribe(EventType.DUNGEON_RAID_STARTED, handle_notification_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_REWARDED, handle_notification_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_FAILED, handle_notification_events)
