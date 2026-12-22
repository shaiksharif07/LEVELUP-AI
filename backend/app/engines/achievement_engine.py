import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.core.events import EventType
from app.core.shared.results.engine_result import EngineResult
from app.models.achievement import AchievementModel, HunterAchievementProgress


@dataclass
class AchievementCompletedEvent:
    """Domain event emitted when an achievement threshold is completed."""

    user_id: uuid.UUID
    achievement_name: str
    gold_reward: int
    xp_reward: int
    title_reward: Optional[str]
    source: str = "AchievementEngine"
    event_type: Any = EventType.ACHIEVEMENT_UNLOCKED


    @property
    def data(self) -> Dict[str, Any]:
        return {
            "user_id": str(self.user_id),
            "achievement_name": self.achievement_name,
            "gold_reward": self.gold_reward,
            "xp_reward": self.xp_reward,
            "title_reward": self.title_reward,
        }



class AchievementEngine:
    """Pure domain engine processing achievement progress increments and completion events."""

    def evaluate_progress(
        self,
        achievement: AchievementModel,
        current_progress_record: Optional[HunterAchievementProgress],
        user_id: uuid.UUID,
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


def evaluate_rules(db: Any, user_id: Any) -> List[str]:
    """Backward compatibility helper evaluating achievements and granting rewards for unlocked ones."""
    from app.models.user import (
        Achievement,
        AchievementConditionType,
        HunterAchievement,
        Profile,
    )

    profile = db.get(Profile, user_id)
    if not profile:
        return []

    achievements = db.execute(select(Achievement)).scalars().all()
    unlocked_names: List[str] = []

    for ach in achievements:
        # Check if already unlocked
        stmt = select(HunterAchievement).where(
            HunterAchievement.hunter_id == user_id,
            HunterAchievement.achievement_id == ach.id,
        )
        existing = db.execute(stmt).scalars().first()
        if existing:
            continue

        should_unlock = False
        if ach.condition_type == AchievementConditionType.LEVEL:
            try:
                target_lvl = int(ach.condition_value)
                if profile.level >= target_lvl:
                    should_unlock = True
            except ValueError:
                pass
        elif ach.condition_type == AchievementConditionType.RANK:
            if profile.rank == ach.condition_value:
                should_unlock = True
        elif ach.condition_type == AchievementConditionType.POWER_SCORE:
            try:
                target_power = int(ach.condition_value)
                if profile.power_score >= target_power:
                    should_unlock = True
            except ValueError:
                pass

        if should_unlock:
            ha = HunterAchievement(
                hunter_id=user_id,
                achievement_id=ach.id,
                unlocked_at=datetime.now(timezone.utc),
            )
            db.add(ha)

            if ach.xp_reward > 0:
                from app.engines.xp_engine import record_xp
                record_xp(db=db, user_id=user_id, source="Achievement Reward", amount=ach.xp_reward)

            unlocked_names.append(ach.name)



    if unlocked_names:
        db.add(profile)
        db.flush()

    return unlocked_names



def seed_achievements(db: Any) -> None:
    """Backward compatibility helper function seeding default achievements into DB."""
    from app.models.user import Achievement, AchievementConditionType

    defaults = [
        ("First Step", "Complete your first quest.", AchievementConditionType.LEVEL, "1", 50),
        ("S-Rank Legend", "Reach S-Rank Hunter status.", AchievementConditionType.RANK, "S", 500),
        ("Monarch's Domain", "Survive a Red Gate.", AchievementConditionType.POWER_SCORE, "1000", 200),
        ("Shadow Army", "Arise 10 Shadow Soldiers.", AchievementConditionType.POWER_SCORE, "5000", 1000),
    ]

    for name, desc, ctype, target, xp_rew in defaults:
        stmt = select(Achievement).where(Achievement.name == name)
        existing = db.execute(stmt).scalars().first()
        if not existing:
            ach = Achievement(name=name, description=desc, condition_type=ctype, condition_value=target, xp_reward=xp_rew)
            db.add(ach)
    db.flush()





