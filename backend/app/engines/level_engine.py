"""Pure domain engine governing Hunter Level, XP Curves, and Level Up rewards."""

import math
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List


from app.core.events import EventType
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
    source: str = "LevelEngine"
    event_type: Any = EventType.LEVEL_UP


    @property
    def data(self) -> Dict[str, Any]:
        return {
            "user_id": str(self.user_id),
            "old_level": self.old_level,
            "new_level": self.new_level,
            "stat_points_gained": self.stat_points_gained,
            "skill_points_gained": self.skill_points_gained,
        }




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


def process_level_up(db: Any, user_id: uuid.UUID) -> Dict[str, Any]:
    """Backward compatibility helper function evaluating level threshold for a user."""
    from app.models.user import Profile

    profile = db.get(Profile, user_id)
    if not profile:
        return {"leveled_up": False, "old_level": 1, "new_level": 1}

    engine = LevelEngine()
    result = engine.process_xp_gain(
        user_id=user_id,
        current_level=profile.level,
        current_xp=profile.xp,
        xp_gained=0,
    )

    if result.success and result.data:
        payload = result.data
        if payload.levels_gained > 0:
            profile.level = payload.new_level
            profile.xp = payload.current_xp
            profile.stat_points += payload.stat_points_gained
            profile.skill_points += payload.skill_points_gained
            db.add(profile)
            return {
                "levelled_up": True,
                "leveled_up": True,
                "old_level": payload.old_level,
                "new_level": payload.new_level,
                "stat_points_gained": payload.stat_points_gained,
            }

    return {"levelled_up": False, "leveled_up": False, "old_level": profile.level, "new_level": profile.level}


