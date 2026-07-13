import uuid
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.user import Profile, Achievement, HunterAchievement, HunterAttribute, HunterRank
from app.engines.xp_engine import record_xp
from app.engines.rank_engine import resolve_rank

# Rank hierarchy dictionary to easily evaluate rank condition triggers
RANK_HIERARCHY = {
    HunterRank.E: 1,
    HunterRank.D: 2,
    HunterRank.C: 3,
    HunterRank.B: 4,
    HunterRank.A: 5,
    HunterRank.S: 6,
    HunterRank.NATIONAL: 7,
    HunterRank.MONARCH: 8,
}


def seed_achievements(db: Session) -> None:
    """
    Seeds rule-based achievements in the database if they don't exist.
    """
    default_achievements = [
        {
            "name": "First Step",
            "description": "Unlock your first development progress achievement.",
            "condition_type": "level",
            "condition_value": "1",
            "xp_reward": 50,
            "icon": "boot",
        },
        {
            "name": "E-Rank Survivor",
            "description": "Reach Level 10 to exit absolute beginner status.",
            "condition_type": "level",
            "condition_value": "10",
            "xp_reward": 100,
            "icon": "sword",
        },
        {
            "name": "Elite Attributes",
            "description": "Reach 30 points in any attribute.",
            "condition_type": "attribute_max",
            "condition_value": "30",
            "xp_reward": 200,
            "icon": "shield",
        },
        {
            "name": "S-Rank Legend",
            "description": "Ascend to S-Rank hunter status.",
            "condition_type": "rank",
            "condition_value": "S",
            "xp_reward": 500,
            "icon": "crown",
        },
    ]

    for ach_data in default_achievements:
        stmt = select(Achievement).where(Achievement.name == ach_data["name"])
        existing = db.execute(stmt).scalar_one_or_none()
        if not existing:
            ach = Achievement(
                name=ach_data["name"],
                description=ach_data["description"],
                condition_type=ach_data["condition_type"],
                condition_value=ach_data["condition_value"],
                xp_reward=ach_data["xp_reward"],
                icon=ach_data["icon"],
            )
            db.add(ach)
    db.commit()


def evaluate_rules(db: Session, user_id: uuid.UUID) -> list[str]:
    """
    Evaluates all rule-based achievements for a specific hunter.
    Unlocks matched achievements, grants reward XP, and returns a list of unlocked names.
    """
    profile = db.get(Profile, user_id)
    if not profile:
        return []

    # Get already unlocked achievements
    stmt_unlocked = select(HunterAchievement.achievement_id).where(
        HunterAchievement.hunter_id == user_id
    )
    unlocked_ids = set(db.execute(stmt_unlocked).scalars().all())

    # Get all achievements rules
    stmt_all = select(Achievement)
    all_achievements = db.execute(stmt_all).scalars().all()

    # Load hunter attributes for checking
    stmt_attrs = select(HunterAttribute).where(HunterAttribute.profile_id == user_id)
    attributes = db.execute(stmt_attrs).scalars().all()
    max_attr_val = max([a.current_value for a in attributes]) if attributes else 0

    newly_unlocked = []

    for ach in all_achievements:
        if ach.id in unlocked_ids:
            continue

        should_unlock = False
        cond_type = ach.condition_type
        cond_val = ach.condition_value

        if cond_type == "level":
            should_unlock = profile.level >= int(cond_val)
        elif cond_type == "attribute_max":
            should_unlock = max_attr_val >= int(cond_val)
        elif cond_type == "power_score":
            should_unlock = profile.power_score >= int(cond_val)
        elif cond_type == "rank":
            current_rank = resolve_rank(profile.power_score)
            req_rank = HunterRank(cond_val)
            # Evaluate hierarchy ranks comparison
            should_unlock = RANK_HIERARCHY.get(current_rank, 0) >= RANK_HIERARCHY.get(req_rank, 0)

        if should_unlock:
            # Create link
            ha = HunterAchievement(
                hunter_id=user_id,
                achievement_id=ach.id,
                unlocked_at=datetime.now(timezone.utc),
            )
            db.add(ha)
            
            # Award XP reward via XPEngine
            record_xp(
                db=db,
                user_id=user_id,
                source="Achievement",
                amount=ach.xp_reward,
            )
            newly_unlocked.append(ach.name)

    if newly_unlocked:
        db.flush()

    return newly_unlocked
