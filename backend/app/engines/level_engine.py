import uuid
from sqlalchemy.orm import Session
from app.models.user import Profile
from app.engines.xp_engine import calculate_required_xp


def process_level_up(db: Session, user_id: uuid.UUID) -> dict:
    """
    Checks if the hunter's current XP exceeds the requirement for their current level.
    Runs iteratively to support multi-level jumps if massive XP is awarded.
    Awards 5 attribute points per level and scales/restores vitals.
    """
    profile = db.get(Profile, user_id)
    if not profile:
        return {"levelled_up": False, "old_level": 1, "new_level": 1}

    original_level = profile.level
    levelled_up = False

    while True:
        req_xp = calculate_required_xp(profile.level)
        if profile.xp >= req_xp:
            profile.xp -= req_xp
            profile.level += 1
            profile.stat_points += 5
            
            # Scale vitals on level up
            profile.max_energy += 10
            profile.energy = profile.max_energy
            profile.max_health += 10
            profile.health = profile.max_health
            
            levelled_up = True
        else:
            break

    if levelled_up:
        db.add(profile)
        db.flush()

    return {
        "levelled_up": levelled_up,
        "old_level": original_level,
        "new_level": profile.level,
    }
