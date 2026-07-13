import logging
from typing import Any
from sqlalchemy.orm import Session
from app.core.events import DomainEvent, event_bus
from app.models.user import User, Profile, Achievement, HunterAchievement, AuditLog
from app.services.gamification import process_gamification_progression, calculate_xp_for_level

import uuid

logger = logging.getLogger(__name__)


def _ensure_uuid(val: Any) -> uuid.UUID | Any:
    if isinstance(val, str):
        try:
            return uuid.UUID(val)
        except ValueError:
            pass
    return val


class AchievementEngine:
    @staticmethod
    def seed_achievements(db: Session) -> None:
        """
        Seeds standard achievements in the database if they don't exist.
        """
        default_achievements = [
            {
                "name": "First Step",
                "description": "Unlock your first development progress achievement.",
                "xp_reward": 50,
                "icon": "boot",
            },
            {
                "name": "E-Rank Survivor",
                "description": "Reach Level 10 to exit absolute beginner status.",
                "xp_reward": 100,
                "icon": "sword",
            },
            {
                "name": "Elite Attributes",
                "description": "Reach 30 points in any attribute.",
                "xp_reward": 200,
                "icon": "shield",
            },
            {
                "name": "S-Rank Legend",
                "description": "Ascend to S-Rank hunter status.",
                "xp_reward": 500,
                "icon": "crown",
            },
        ]
        from sqlalchemy import select
        for ach_data in default_achievements:
            stmt = select(Achievement).where(Achievement.name == ach_data["name"])
            existing = db.execute(stmt).scalar_one_or_none()
            if not existing:
                ach = Achievement(**ach_data)
                db.add(ach)
        db.commit()

    @staticmethod
    def check_and_unlock(db: Session, user_id: Any) -> list[str]:
        """
        Evaluates the user's current Profile and stats to unlock achievements.
        Returns a list of names of newly unlocked achievements.
        """
        from sqlalchemy import select
        
        user_id = _ensure_uuid(user_id)
        profile = db.get(Profile, user_id)
        if not profile:
            return []

        # Find achievements already unlocked
        stmt_unlocked = select(HunterAchievement.achievement_id).where(HunterAchievement.hunter_id == user_id)
        unlocked_ids = set(db.execute(stmt_unlocked).scalars().all())

        newly_unlocked = []
        stmt_all = select(Achievement)
        all_achievements = db.execute(stmt_all).scalars().all()

        for ach in all_achievements:
            if ach.id in unlocked_ids:
                continue

            # Check criteria
            should_unlock = False
            if ach.name == "First Step":
                should_unlock = True  # Awarded on first activity check
            elif ach.name == "E-Rank Survivor":
                if profile.level >= 10:
                    should_unlock = True
            elif ach.name == "Elite Attributes":
                attributes = [
                    profile.strength, profile.agility, profile.vitality,
                    profile.intelligence, profile.sense, profile.discipline,
                    profile.knowledge, profile.charisma
                ]
                if any(attr >= 30 for attr in attributes):
                    should_unlock = True
            elif ach.name == "S-Rank Legend":
                if profile.rank == "S":
                    should_unlock = True

            if should_unlock:
                # Unlock!
                ha = HunterAchievement(hunter_id=user_id, achievement_id=ach.id)
                db.add(ha)
                
                # Award reward XP
                profile.xp += ach.xp_reward
                newly_unlocked.append(ach.name)
                
                # Log audit event
                audit_log = AuditLog(
                    user_id=user_id,
                    event_type="ACHIEVEMENT_UNLOCKED",
                    details=f"Unlocked achievement: {ach.name}. Awarded {ach.xp_reward} XP.",
                )
                db.add(audit_log)

        if newly_unlocked:
            # Trigger progression check recursively in case reward XP triggered level ups!
            process_gamification_progression(profile)
            db.commit()

        return newly_unlocked


class DashboardService:
    @staticmethod
    def get_dashboard(db: Session, user_id: Any) -> dict:
        """
        Builds the complete Solo Leveling system interface dataset.
        """
        from sqlalchemy import select
        
        user_id = _ensure_uuid(user_id)
        user = db.get(User, user_id)
        if not user or not user.profile:
            raise ValueError("User profile not found.")

        profile = user.profile
        
        # Calculate XP progress details
        current_xp = profile.xp
        next_level_xp = calculate_xp_for_level(profile.level)
        xp_percentage = round((current_xp / next_level_xp) * 100, 2) if next_level_xp > 0 else 0.0

        # Unlocked achievements
        stmt = select(Achievement).join(HunterAchievement).where(HunterAchievement.hunter_id == user_id)
        achievements = db.execute(stmt).scalars().all()

        unlocked_ach_list = [
            {
                "id": ach.id,
                "name": ach.name,
                "description": ach.description,
                "xp_reward": ach.xp_reward,
                "icon": ach.icon
            }
            for ach in achievements
        ]

        return {
            "hunter_name": user.username,
            "level": profile.level,
            "rank": profile.rank,
            "xp_current": current_xp,
            "xp_next_level": next_level_xp,
            "xp_percentage": xp_percentage,
            "gold": profile.gold,
            "energy": profile.energy,
            "max_energy": profile.max_energy,
            "health": profile.health,
            "max_health": profile.max_health,
            "strength": profile.strength,
            "agility": profile.agility,
            "vitality": profile.vitality,
            "intelligence": profile.intelligence,
            "sense": profile.sense,
            "discipline": profile.discipline,
            "knowledge": profile.knowledge,
            "charisma": profile.charisma,
            "unspent_points": profile.stat_points,
            "unlocked_achievements": unlocked_ach_list,
        }


class GamificationService:
    @staticmethod
    def spend_attribute_points(db: Session, user_id: Any, points_spent: dict) -> dict:
        """
        Validates and spends earned attribute points on the hunter profile.
        """
        from app.services.gamification import calculate_rank_for_attributes
        
        user_id = _ensure_uuid(user_id)
        profile = db.get(Profile, user_id)
        if not profile:
            raise ValueError("Profile not found.")

        total_spent = sum(points_spent.values())
        if total_spent <= 0:
            raise ValueError("Must spend at least 1 point.")
        if total_spent > profile.stat_points:
            raise ValueError("Insufficient unspent attribute points.")

        # Apply points
        profile.strength += points_spent.get("strength", 0)
        profile.agility += points_spent.get("agility", 0)
        profile.vitality += points_spent.get("vitality", 0)
        profile.intelligence += points_spent.get("intelligence", 0)
        profile.sense += points_spent.get("sense", 0)
        profile.discipline += points_spent.get("discipline", 0)
        profile.knowledge += points_spent.get("knowledge", 0)
        profile.charisma += points_spent.get("charisma", 0)
        
        # Deduct unspent points
        profile.stat_points -= total_spent

        # Recalculate rank
        profile.rank = calculate_rank_for_attributes(
            strength=profile.strength,
            agility=profile.agility,
            vitality=profile.vitality,
            intelligence=profile.intelligence,
            sense=profile.sense,
            discipline=profile.discipline,
            knowledge=profile.knowledge,
            charisma=profile.charisma,
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)

        # Evaluate achievement status dynamically on stats/rank modification
        AchievementEngine.check_and_unlock(db, user_id)
        
        # Create audit log
        audit_log = AuditLog(
            user_id=user_id,
            event_type="STATS_UPDATED",
            details=f"Spent {total_spent} stat points. New Rank: {profile.rank}.",
        )
        db.add(audit_log)
        db.commit()
        
        return {
            "success": True,
            "new_profile": profile
        }


def handle_activity_completed_event(db: Session, event: DomainEvent) -> None:
    """
    Subscribed to activity/domain events:
    - workout_completed
    - study_completed
    - finance_completed
    - habit_completed
    
    Awards XP & Gold, updates levels/ranks, checks achievements, and audits the event.
    """
    user_id = _ensure_uuid(event.user_id)
    xp_gained = event.data.get("xp_reward", 20)
    gold_gained = event.data.get("gold_reward", 10)
    activity_name = event.data.get("activity_name", "Development Workout")

    profile = db.get(Profile, user_id)
    if not profile:
        logger.warning(f"No profile found for user_id: {user_id} in handler.")
        return

    # Update balances
    profile.xp += xp_gained
    profile.gold += gold_gained

    # Process level progression
    prog = process_gamification_progression(profile)

    # Logging audit event
    audit_msg = f"Completed activity '{activity_name}'. Gained {xp_gained} XP, {gold_gained} Gold."
    if prog["levelled_up"]:
        audit_msg += f" LEVEL UP: {prog['old_level']} -> {prog['new_level']}!"
    if prog["rank_changed"]:
        audit_msg += f" RANK SHIFT: {prog['old_rank']} -> {prog['new_rank']}!"

    log = AuditLog(
        user_id=user_id,
        event_type="ACTIVITY_COMPLETED",
        details=audit_msg,
    )
    db.add(log)
    db.commit()

    # Trigger Achievement Engine validation
    AchievementEngine.check_and_unlock(db, user_id)


# Register handlers on EventBus for reusability across future modules
event_bus.subscribe("workout_completed", handle_activity_completed_event)
event_bus.subscribe("study_completed", handle_activity_completed_event)
event_bus.subscribe("finance_completed", handle_activity_completed_event)
event_bus.subscribe("habit_completed", handle_activity_completed_event)
