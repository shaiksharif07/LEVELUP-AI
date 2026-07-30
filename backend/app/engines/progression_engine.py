"""Central domain engine orchestrating Hunter progression pipeline."""

import uuid
from dataclasses import dataclass, field
from typing import List


from app.core.shared.results.engine_result import EngineResult
from app.engines.level_engine import LevelProgressionPayload
from app.engines.stat_calculation_engine import CalculatedStats


@dataclass
class HunterProgressionUpdatePayload:
    user_id: uuid.UUID
    old_level: int
    new_level: int
    levels_gained: int
    xp_gained: int
    gold_gained: int
    new_power_score: int
    calculated_stats: CalculatedStats
    unlocked_achievements: List[str] = field(default_factory=list)
    unlocked_titles: List[str] = field(default_factory=list)


class ProgressionEngine:
    """Pure domain engine orchestrating progression pipeline state changes."""

    def evaluate_progression_step(
        self,
        user_id: uuid.UUID,
        level_payload: LevelProgressionPayload,
        calculated_stats: CalculatedStats,
        xp_gained: int,
        gold_gained: int,
    ) -> EngineResult[HunterProgressionUpdatePayload]:
        """Aggregate progression outcomes, calculate updated power score, and emit progression payload."""
        payload = HunterProgressionUpdatePayload(
            user_id=user_id,
            old_level=level_payload.old_level,
            new_level=level_payload.new_level,
            levels_gained=level_payload.levels_gained,
            xp_gained=xp_gained,
            gold_gained=gold_gained,
            new_power_score=calculated_stats.power_score,
            calculated_stats=calculated_stats,
        )
        return EngineResult.ok(data=payload)
