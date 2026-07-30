"""Dungeon Lifecycle Service handling aggregate state transitions for dungeon raids."""

import logging
import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.engines.dungeon_engine import DungeonEngine
from app.models.dungeon import DungeonRaid, DungeonRaidStatus

logger = logging.getLogger(__name__)


class DungeonLifecycleService:
    """Service owning DungeonRaid aggregate state lifecycle transitions."""

    def __init__(self, engine: Optional[DungeonEngine] = None) -> None:
        self.engine = engine or DungeonEngine()

    def handle_rewards_granted(self, db: Session, event: DomainEvent) -> None:
        """Handle REWARDS_GRANTED event and transition DungeonRaid state to REWARDED."""
        data = event.data
        if data.get("target_entity_type") != "dungeon_raid":
            return

        raid_id_str = data.get("target_entity_id")
        if not raid_id_str:
            logger.error("RewardsGrantedEvent missing target_entity_id.")
            return

        raid_id = uuid.UUID(raid_id_str)
        stmt = select(DungeonRaid).where(DungeonRaid.id == raid_id)
        raid = db.execute(stmt).scalars().first()

        if not raid:
            logger.error(f"DungeonRaid {raid_id} not found during lifecycle transition.")
            return

        if raid.status == DungeonRaidStatus.REWARDED:
            logger.info(f"DungeonRaid {raid_id} is already in REWARDED status.")
            return

        reward_context = data.get("reward_context", {})
        result = self.engine.finalize_rewards(raid, reward_context)

        db.add(result.entity)
        db.flush()

        logger.info(f"DungeonRaid {raid_id} status transitioned to REWARDED by DungeonLifecycleService.")

        for event_item in result.events:
            event_bus.publish(db, event_item)


dungeon_lifecycle_service = DungeonLifecycleService()


def handle_rewards_granted_event(db: Session, event: DomainEvent) -> None:
    """Event handler proxy for REWARDS_GRANTED events."""
    dungeon_lifecycle_service.handle_rewards_granted(db, event)


def register_dungeon_lifecycle_subscriber() -> None:
    """Register lifecycle service handler to REWARDS_GRANTED event."""
    event_bus.subscribe(EventType.REWARDS_GRANTED, handle_rewards_granted_event)
