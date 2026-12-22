import logging

from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.engines import calculate_power_score, resolve_rank
from app.models.user import Profile

logger = logging.getLogger(__name__)


def handle_rank_update_event(db: Session, event: DomainEvent) -> None:
    """
    Subscribes to stats/level changes. Recalculates power score and updates rank if threshold is passed.
    """
    profile = db.get(Profile, event.user_id)
    if not profile:
        return

    # 1. Recalculate Power Score using PowerEngine
    old_power = profile.power_score
    new_power = calculate_power_score(db, event.user_id)
    logger.info(f"Hunter {event.user_id} Power Score recalculated: {old_power} -> {new_power}")

    # 2. Resolve Rank using RankEngine
    old_rank = resolve_rank(old_power)
    new_rank = resolve_rank(new_power)

    if old_rank != new_rank:
        logger.info(f"Hunter {event.user_id} RANK SHIFT: {old_rank} -> {new_rank}")
        
        # Publish Rank Up event
        rank_up_event = DomainEvent(
            event_type=EventType.RANK_UP,
            user_id=event.user_id,
            source="RankEngine",
            data={
                "old_rank": old_rank.value,
                "new_rank": new_rank.value
            }
        )
        event_bus.publish(db, rank_up_event)


def register_rank_subscriber() -> None:
    event_bus.subscribe(EventType.LEVEL_UP, handle_rank_update_event)
    event_bus.subscribe(EventType.STATS_UPDATED, handle_rank_update_event)
