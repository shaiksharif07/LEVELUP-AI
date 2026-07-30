"""Pure domain engine governing Hunter Level, XP Curves, and Level Up rewards."""

import math
import uuid
from dataclasses import dataclass
from typing import List

from app.core.shared.results.engine_result import EngineResult


MAX_HUNTER_LEVEL = 100
STAT_POINTS_PER_LEVEL = 5
SKILL_POINTS_PER_LEVEL = 1


@dataclass
class HunterLevelUpEvent:
    """Domain event emitted when a hunter levels up."""

    user_id: uuid.UUID
    old_level: int
    new_level: int
    stat_points_gained: int
    skill_points_gained: int
    event_type: str = "HunterLevelUpEvent"


@dataclass
class LevelProgressionPayload:
    old_level: int
    new_level: int
    levels_gained: int
    current_xp: int
    next_level_xp: int
    stat_points_gained: int
    skill_points_gained: int


class LevelEngine:
    """Pure domain engine managing XP requirements, level ups, and point distributions."""

    @staticmethod
    def get_xp_for_level(level: int) -> int:
        """Calculate total cumulative XP needed to complete a level."""
        if level >= MAX_HUNTER_LEVEL:
            return 999_999_999
        return int(100 * math.pow(level, 1.5))

    def process_xp_gain(
        self,
        user_id: uuid.UUID,
        current_level: int,
        current_xp: int,
        xp_gained: int,
    ) -> EngineResult[LevelProgressionPayload]:
        """Process XP addition, evaluate level threshold crossings, and compute awarded stat/skill points."""
        if current_level >= MAX_HUNTER_LEVEL:
            payload = LevelProgressionPayload(
                old_level=MAX_HUNTER_LEVEL,
                new_level=MAX_HUNTER_LEVEL,
                levels_gained=0,
                current_xp=0,
                next_level_xp=999_999_999,
                stat_points_gained=0,
                skill_points_gained=0,
            )
            return EngineResult.ok(data=payload)

        total_xp = current_xp + xp_gained
        new_level = current_level
        levels_gained = 0

        while new_level < MAX_HUNTER_LEVEL:
            req_xp = self.get_xp_for_level(new_level)
            if total_xp >= req_xp:
                total_xp -= req_xp
                new_level += 1
                levels_gained += 1
            else:
                break

        if new_level >= MAX_HUNTER_LEVEL:
            new_level = MAX_HUNTER_LEVEL
            total_xp = 0

        stat_points_gained = levels_gained * STAT_POINTS_PER_LEVEL
        skill_points_gained = levels_gained * SKILL_POINTS_PER_LEVEL

        events: List[HunterLevelUpEvent] = []
        if levels_gained > 0:
            events.append(
                HunterLevelUpEvent(
                    user_id=user_id,
                    old_level=current_level,
                    new_level=new_level,
                    stat_points_gained=stat_points_gained,
                    skill_points_gained=skill_points_gained,
                )
            )

        payload = LevelProgressionPayload(
            old_level=current_level,
            new_level=new_level,
            levels_gained=levels_gained,
            current_xp=total_xp,
            next_level_xp=self.get_xp_for_level(new_level),
            stat_points_gained=stat_points_gained,
            skill_points_gained=skill_points_gained,
        )

        return EngineResult.ok(data=payload, events=events)
