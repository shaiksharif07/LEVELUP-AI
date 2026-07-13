import math
from app.models.user import Profile


def calculate_xp_for_level(level: int) -> int:
    """
    Returns the required XP to progress from the given level to the next.
    Formula: Required XP(L) = 100 * (L ^ 1.5)
    """
    if level < 1:
        return 100
    return int(100 * math.pow(level, 1.5))


def calculate_rank_for_attributes(
    strength: int,
    agility: int,
    vitality: int,
    intelligence: int,
    sense: int,
    discipline: int,
    knowledge: int,
    charisma: int,
) -> str:
    """
    Calculates the hunter rank E, D, C, B, A, or S based on the sum of all attribute points.
    - Rank E: Attribute Sum < 90
    - Rank D: 90 <= Attribute Sum < 130
    - Rank C: 130 <= Attribute Sum < 180
    - Rank B: 180 <= Attribute Sum < 240
    - Rank A: 240 <= Attribute Sum < 320
    - Rank S: Attribute Sum >= 320
    """
    total = (
        strength
        + agility
        + vitality
        + intelligence
        + sense
        + discipline
        + knowledge
        + charisma
    )
    if total < 90:
        return "E"
    elif total < 130:
        return "D"
    elif total < 180:
        return "C"
    elif total < 240:
        return "B"
    elif total < 320:
        return "A"
    else:
        return "S"


def process_gamification_progression(profile: Profile) -> dict:
    """
    Evaluates level progression iteratively based on current XP.
    Awards unspent points (5 per level), scales max health/energy,
    and updates the hunter rank based on current stats.
    Returns metadata detailing if a level-up or rank-up occurred.
    """
    original_level = profile.level
    original_rank = profile.rank

    # 1. Iterative Level-Up logic
    while True:
        req_xp = calculate_xp_for_level(profile.level)
        if profile.xp >= req_xp:
            profile.xp -= req_xp
            profile.level += 1
            profile.stat_points += 5
            
            # Vitals growth on level up
            profile.max_energy += 10
            profile.energy = profile.max_energy
            profile.max_health += 10
            profile.health = profile.max_health
        else:
            break

    # 2. Recalculate Rank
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

    return {
        "levelled_up": profile.level > original_level,
        "old_level": original_level,
        "new_level": profile.level,
        "rank_changed": profile.rank != original_rank,
        "old_rank": original_rank,
        "new_rank": profile.rank,
    }
