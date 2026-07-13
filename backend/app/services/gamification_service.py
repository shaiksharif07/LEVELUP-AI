import uuid
import logging
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import (
    User,
    Profile,
    HunterAttribute,
    InventoryItem,
    HunterAchievement,
    Achievement,
    HunterTimeline,
    Notification,
)
from app.engines import (
    calculate_required_xp,
    get_today_xp,
    resolve_rank,
    get_next_rank_progress,
)

logger = logging.getLogger(__name__)


def _ensure_uuid(val: Any) -> uuid.UUID | Any:
    if isinstance(val, str):
        try:
            return uuid.UUID(val)
        except ValueError:
            pass
    return val


class DashboardService:
    @staticmethod
    def get_dashboard(db: Session, user_id: Any) -> dict:
        """
        Builds the complete Solo Leveling system interface dataset.
        """
        user_id = _ensure_uuid(user_id)
        user = db.get(User, user_id)
        if not user or not user.profile:
            raise ValueError("User profile not found.")

        profile = user.profile

        # 1. XP details
        xp_required = calculate_required_xp(profile.level)
        today_xp = get_today_xp(db, user_id)

        # 2. Rank & Power Score details
        resolved_rank_enum = resolve_rank(profile.power_score)
        rank_progress = get_next_rank_progress(profile.power_score)

        # 3. Attributes
        stmt_attrs = select(HunterAttribute).where(HunterAttribute.profile_id == user_id)
        attributes = db.execute(stmt_attrs).scalars().all()

        # 4. Unified Inventory Items
        stmt_inv = select(InventoryItem).where(InventoryItem.user_id == user_id)
        inventory = db.execute(stmt_inv).scalars().all()

        # 5. Unlocked Achievements with date
        stmt_ach = select(Achievement, HunterAchievement.unlocked_at).join(
            HunterAchievement, HunterAchievement.achievement_id == Achievement.id
        ).where(HunterAchievement.hunter_id == user_id)
        ach_results = db.execute(stmt_ach).all()
        
        unlocked_achievements = [
            {
                "name": ach.name,
                "description": ach.description,
                "xp_reward": ach.xp_reward,
                "icon": ach.icon,
                "unlocked_at": unlocked_at,
            }
            for ach, unlocked_at in ach_results
        ]

        # 6. Timeline records
        stmt_tl = select(HunterTimeline).where(HunterTimeline.user_id == user_id).order_by(
            HunterTimeline.created_at.desc()
        ).limit(20)
        timeline = db.execute(stmt_tl).scalars().all()

        # 7. Notifications
        stmt_nt = select(Notification).where(Notification.user_id == user_id).order_by(
            Notification.created_at.desc()
        ).limit(20)
        notifications = db.execute(stmt_nt).scalars().all()

        return {
            "username": user.username,
            "guild": profile.guild,
            "level": profile.level,
            "xp": profile.xp,
            "xp_required": xp_required,
            "power_score": profile.power_score,
            "rank": resolved_rank_enum.value,
            "class_type": profile.class_type.value,
            "title": profile.title,
            "status": profile.status.value,
            "streak": profile.streak,
            "unspent_points": profile.stat_points,
            
            "gold": profile.gold,
            "energy": profile.energy,
            "max_energy": profile.max_energy,
            "health": profile.health,
            "max_health": profile.max_health,
            
            "today_xp": today_xp,
            "next_rank_progress": rank_progress,
            
            "attributes": attributes,
            "inventory": inventory,
            "unlocked_achievements": unlocked_achievements,
            "timeline": timeline,
            "notifications": notifications,
            
            "system": {
                "version": "0.4.0",
                "hunter_rank_progress": rank_progress,
                "active_multiplier": 1.2 if profile.streak >= 3 else 1.0,
            },
        }
