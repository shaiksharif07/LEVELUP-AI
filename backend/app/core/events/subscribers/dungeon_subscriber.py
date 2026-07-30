"""Dungeon event subscriber executing reward engine calculations and dispatching RewardsGrantedEvent."""

import logging
import uuid
from datetime import datetime, timezone
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent, RewardsGrantedEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.engines.reward_engine import RewardCommand, RewardEngine, RewardSource
from app.models.dungeon import DungeonRaid, DungeonRaidStatus
from app.models.quest import RewardType
from app.models.user import HunterRank, Profile

logger = logging.getLogger(__name__)


DIFFICULTY_SCALARS: Dict[HunterRank, float] = {
    HunterRank.E: 1.0,
    HunterRank.D: 1.25,
    HunterRank.C: 1.6,
    HunterRank.B: 2.1,
    HunterRank.A: 2.8,
    HunterRank.S: 4.0,
    HunterRank.NATIONAL: 5.0,
    HunterRank.MONARCH: 6.0,
}


def handle_dungeon_completed_event(db: Session, event: DomainEvent) -> None:
    """
    Subscriber that intercepts dungeon completion, computes multipliers, executes
    the RewardEngine, and emits a RewardsGrantedEvent for the aggregate lifecycle service.
    """
    raid_id_str = event.data.get("raid_id")
    if not raid_id_str:
        logger.error("Dungeon completed event missing raid_id.")
        return

    raid_id = uuid.UUID(raid_id_str)
    stmt = select(DungeonRaid).where(DungeonRaid.id == raid_id)
    raid = db.execute(stmt).scalars().first()

    if not raid:
        logger.error(f"Raid session {raid_id} not found in database.")
        return

    if raid.status != DungeonRaidStatus.COMPLETED:
        logger.warning(f"Raid session {raid_id} is in status '{raid.status.value}', skipping rewards.")
        return

    profile = db.get(Profile, raid.hunter_id)
    if not profile:
        logger.error(f"Hunter profile {raid.hunter_id} not found.")
        return

    template = raid.instance.template

    # 1. Resolve Reward Policy multipliers
    streak_mult = 1.0 + min(0.5, 0.05 * profile.streak)
    difficulty_mult = DIFFICULTY_SCALARS.get(template.rank_requirement, 1.0)
    event_mult = 1.0

    base_xp = template.base_xp
    base_gold = template.base_gold

    final_xp = int(base_xp * streak_mult * difficulty_mult)
    final_gold = int(base_gold * streak_mult)

    # 2. Formulate Reward Commands
    commands = [
        RewardCommand(reward_type=RewardType.XP, value=final_xp),
        RewardCommand(reward_type=RewardType.GOLD, value=final_gold),
    ]

    logger.info(
        f"Processing rewards for Hunter {raid.hunter_id} on clearing gate '{template.title}': "
        f"Base XP={base_xp}, Final XP={final_xp} (streak={profile.streak}, diff_mult={difficulty_mult})"
    )

    try:
        # 3. Delegate reward execution to RewardEngine
        reward_engine = RewardEngine()
        reward_engine.grant_rewards(
            db=db,
            user_id=raid.hunter_id,
            commands=commands,
            source=RewardSource.DUNGEON,
        )

        reward_context = {
            "base_xp": base_xp,
            "base_gold": base_gold,
            "difficulty_multiplier": difficulty_mult,
            "streak_multiplier": streak_mult,
            "event_multiplier": event_mult,
            "final_xp": final_xp,
            "final_gold": final_gold,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

        # 4. Emit RewardsGrantedEvent (Lifecycle Service will handle DungeonRaid aggregate transition)
        rewards_granted_event = RewardsGrantedEvent(
            user_id=raid.hunter_id,
            target_entity_type="dungeon_raid",
            target_entity_id=raid.id,
            xp_granted=final_xp,
            gold_granted=final_gold,
            items_granted=[],
            reward_context=reward_context,
        )

        event_bus.publish(db, rewards_granted_event)
        logger.info(f"Published RewardsGrantedEvent for raid {raid_id}.")

    except Exception as e:
        logger.error(f"Failed to process dungeon clear rewards for raid {raid_id}: {str(e)}")
        raise e


def register_dungeon_subscriber() -> None:
    """Registers the dungeon completed subscriber handler to the EventBus."""
    event_bus.subscribe(EventType.DUNGEON_RAID_COMPLETED, handle_dungeon_completed_event)
