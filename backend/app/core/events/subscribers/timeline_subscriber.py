import logging
import uuid

from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.models.dungeon import DungeonRaid
from app.models.user import HunterTimeline, TimelineEventType

logger = logging.getLogger(__name__)


def handle_timeline_events(db: Session, event: DomainEvent) -> None:
    """
    Subscribes to all completion/milestone events and appends them to the Hunter's timeline feed.
    """
    timeline_evt_type = None
    title = ""
    details = ""

    # Map EventType to TimelineEventType
    if event.event_type in (
        EventType.WORKOUT_COMPLETED,
        EventType.STUDY_COMPLETED,
        EventType.FINANCE_COMPLETED,
        EventType.HABIT_COMPLETED,
    ):
        timeline_evt_type = TimelineEventType.ACTIVITY_COMPLETED
        activity_name = event.data.get("activity_name", "Training")
        xp_val = event.data.get("xp_reward", 20)
        title = f"Completed {activity_name}"
        details = f"Earned {xp_val} XP from completion of '{activity_name}'."
        
    elif event.event_type == EventType.LEVEL_UP:
        timeline_evt_type = TimelineEventType.LEVEL_UP
        new_lvl = event.data.get("new_level", 2)
        title = f"Reached Level {new_lvl}"
        details = f"Hunter card status upgraded to Level {new_lvl}."
        
    elif event.event_type == EventType.ACHIEVEMENT_UNLOCKED:
        timeline_evt_type = TimelineEventType.ACHIEVEMENT_UNLOCKED
        ach_name = event.data.get("achievement_name", "First Step")
        title = f"Unlocked Achievement: {ach_name}"
        details = f"Milestone '{ach_name}' evaluated and claimed."
        
    elif event.event_type == EventType.RANK_UP:
        timeline_evt_type = TimelineEventType.RANK_UP
        new_rank = event.data.get("new_rank", "D")
        title = f"Rank Shift: Rank {new_rank}"
        details = f"Aura index measured. Rank shifted to '{new_rank}'."
        
    elif event.event_type == EventType.DUNGEON_RAID_REWARDED:
        timeline_evt_type = TimelineEventType.ACTIVITY_COMPLETED
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                title = f"Cleared Gate: {raid.instance.template.title}"
                details = (
                    f"Successfully conquered the {raid.instance.template.rank_requirement.value}-Rank gate. "
                    f"Defeated boss '{raid.instance.template.boss_name}'. "
                    f"Earned {event.data.get('xp_earned', 0)} XP and {event.data.get('gold_earned', 0)} Gold."
                )
            else:
                title = "Cleared Gate"
                details = "Dungeon raid completed and rewards granted."
        else:
            title = "Cleared Gate"
            details = "Dungeon raid completed and rewards granted."

    elif event.event_type == EventType.DUNGEON_RAID_FAILED:
        timeline_evt_type = TimelineEventType.ACTIVITY_COMPLETED
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                title = f"Failed Gate: {raid.instance.template.title}"
                details = f"Raid attempt failed. Reason: {event.data.get('reason', 'Time Limit Exceeded')}."
            else:
                title = "Failed Gate"
                details = "Dungeon raid attempt failed."
        else:
            title = "Failed Gate"
            details = "Dungeon raid attempt failed."

    else:
        return

    timeline_entry = HunterTimeline(
        user_id=event.user_id,
        event_type=timeline_evt_type,
        source=event.source,
        title=title,
        details=details,
    )
    db.add(timeline_entry)
    db.flush()
    logger.info(f"Timeline record generated for user {event.user_id}: '{title}'")


def register_timeline_subscriber() -> None:
    # Register to all relevant events
    event_bus.subscribe(EventType.WORKOUT_COMPLETED, handle_timeline_events)
    event_bus.subscribe(EventType.STUDY_COMPLETED, handle_timeline_events)
    event_bus.subscribe(EventType.FINANCE_COMPLETED, handle_timeline_events)
    event_bus.subscribe(EventType.HABIT_COMPLETED, handle_timeline_events)
    event_bus.subscribe(EventType.LEVEL_UP, handle_timeline_events)
    event_bus.subscribe(EventType.ACHIEVEMENT_UNLOCKED, handle_timeline_events)
    event_bus.subscribe(EventType.RANK_UP, handle_timeline_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_REWARDED, handle_timeline_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_FAILED, handle_timeline_events)
