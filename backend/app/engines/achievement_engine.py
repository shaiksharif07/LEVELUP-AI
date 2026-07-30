"""Pure domain engine evaluating achievement unlocks and tracking progress."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.achievement import AchievementModel, HunterAchievementProgress


@dataclass
class AchievementCompletedEvent:
    """Domain event emitted when an achievement threshold is completed."""

    user_id: str
    achievement_name: str
    gold_reward: int
    xp_reward: int
    title_reward: Optional[str]
    event_type: str = "AchievementCompletedEvent"


class AchievementEngine:
    """Pure domain engine processing achievement progress increments and completion events."""

    def evaluate_progress(
        self,
        achievement: AchievementModel,
        current_progress_record: Optional[HunterAchievementProgress],
        user_id: str,
        increment_amount: int = 1,
    ) -> EngineResult[HunterAchievementProgress]:
        """Evaluate progress increment and determine if achievement status transitions to completed."""
        if current_progress_record and current_progress_record.is_completed:
            return EngineResult.ok(data=current_progress_record)

        current_val = current_progress_record.current_progress if current_progress_record else 0
        new_val = current_val + increment_amount

        is_newly_completed = new_val >= achievement.target_threshold

        record = current_progress_record or HunterAchievementProgress(
            user_id=user_id,
            achievement_id=achievement.id,
            current_progress=new_val,
            is_completed=is_newly_completed,
            completed_at=datetime.now(timezone.utc) if is_newly_completed else None,
        )

        record.current_progress = new_val
        if is_newly_completed:
            record.is_completed = True
            record.completed_at = datetime.now(timezone.utc)

        events: List[AchievementCompletedEvent] = []
        if is_newly_completed:
            events.append(
                AchievementCompletedEvent(
                    user_id=user_id,
                    achievement_name=achievement.name,
                    gold_reward=achievement.gold_reward,
                    xp_reward=achievement.xp_reward,
                    title_reward=achievement.title_reward,
                )
            )

        return EngineResult.ok(data=record, events=events)
