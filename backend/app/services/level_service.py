"""Service handling XP gain orchestration and Level Up state transitions."""

import logging
import uuid
from typing import Optional

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.level_engine import LevelEngine, LevelProgressionPayload
from app.models.user import Profile, XPHistory

logger = logging.getLogger(__name__)


class LevelService:
    """Service orchestrating hunter XP acquisition and level progression."""

    def __init__(self, level_engine: Optional[LevelEngine] = None) -> None:
        self.engine = level_engine or LevelEngine()

    def grant_xp(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        xp_amount: int,
        source: str = "quest_completion",
    ) -> LevelProgressionPayload:
        """Grant XP to a hunter, evaluate potential level-up threshold, and persist updated profile."""
        with uow:
            profile = uow.db.get(Profile, user_id)
            if not profile:
                raise ValueError("Hunter profile not found.")

            # Record XP History entry
            history = XPHistory(
                user_id=user_id,
                source=source,
                amount=xp_amount,
                multiplier=1.0,
            )
            uow.db.add(history)

            # Process XP gain via pure domain LevelEngine
            result = self.engine.process_xp_gain(
                user_id=user_id,
                current_level=profile.level,
                current_xp=profile.xp,
                xp_gained=xp_amount,
            )

            if not result.success or not result.data:
                raise ValueError(result.primary_error or "Failed to process XP gain.")

            payload = result.data
            profile.level = payload.new_level
            profile.xp = payload.current_xp
            profile.stat_points += payload.stat_points_gained
            profile.skill_points += payload.skill_points_gained

            uow.db.add(profile)
            uow.collect_events(result.events)

            if payload.levels_gained > 0:
                logger.info(
                    f"Hunter {user_id} leveled up to {payload.new_level}! Awarded {payload.stat_points_gained} stat points."
                )

            return payload
