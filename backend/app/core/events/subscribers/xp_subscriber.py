import logging

from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.engines import process_level_up, record_xp

logger = logging.getLogger(__name__)


def handle_xp_gain_event(db: Session, event: DomainEvent) -> None:
    """
    Subscribes to completion events and coordinates XP gains and level-up checks.
    """
    xp_amount = event.data.get("xp_reward", 20)
    gold_amount = event.data.get("gold_reward", 10)
    multiplier = event.data.get("multiplier", 1.0)
    
    # 1. Record XP in History
    earned_xp = record_xp(
        db=db,
        user_id=event.user_id,
        source=event.source,
        amount=xp_amount,
        multiplier=multiplier,
    )
    logger.info(f"Hunter {event.user_id} earned {earned_xp} XP from '{event.source}'")

    # 2. Award gold if present in payload
    if gold_amount > 0:
        from app.engines import award_gold
        award_gold(db=db, user_id=event.user_id, amount=int(gold_amount * multiplier))

    # 3. Check for level progress transitions
    result = process_level_up(db=db, user_id=event.user_id)
    if result["levelled_up"]:
        logger.info(f"Hunter {event.user_id} LEVEL UP! {result['old_level']} -> {result['new_level']}")
        
        # Publish Level Up event
        level_up_event = DomainEvent(
            event_type=EventType.LEVEL_UP,
            user_id=event.user_id,
            source="LevelEngine",
            data={
                "old_level": result["old_level"],
                "new_level": result["new_level"]
            }
        )
        event_bus.publish(db, level_up_event)
        
        # Publish Stats Updated event to recalculate Power Score
        stats_event = DomainEvent(
            event_type=EventType.STATS_UPDATED,
            user_id=event.user_id,
            source="LevelEngine",
            data={"reason": f"Level Up to {result['new_level']}"}
        )
        event_bus.publish(db, stats_event)
    else:
        # If no level-up, stats might still need recalculation if attributes changed (not typical on direct XP gain, but good practice)
        stats_event = DomainEvent(
            event_type=EventType.STATS_UPDATED,
            user_id=event.user_id,
            source="XPEngine",
            data={"reason": "XP Accumulation"}
        )
        event_bus.publish(db, stats_event)


def register_xp_subscriber() -> None:
    event_bus.subscribe(EventType.WORKOUT_COMPLETED, handle_xp_gain_event)
    event_bus.subscribe(EventType.STUDY_COMPLETED, handle_xp_gain_event)
    event_bus.subscribe(EventType.FINANCE_COMPLETED, handle_xp_gain_event)
    event_bus.subscribe(EventType.HABIT_COMPLETED, handle_xp_gain_event)
