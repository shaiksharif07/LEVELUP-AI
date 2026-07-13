import uuid
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app.models.user import Profile, HunterAttribute, InventoryItem

# Configurables weights for stats balancing
POWER_WEIGHTS = {
    "strength": 10,
    "agility": 10,
    "vitality": 10,
    "intelligence": 10,
    "perception": 10,
    "discipline": 12,
    "knowledge": 11,
    "charisma": 8,
}


def calculate_power_score(db: Session, user_id: uuid.UUID) -> int:
    """
    Computes a Hunter's Power Score:
    Power = Sum(Attribute_Value * Weight) + (Level * 20) + Sum(Equipped Gear Power Bonus)
    """
    profile = db.get(Profile, user_id)
    if not profile:
        return 0

    # 1. Sum up core attributes
    stmt_attrs = select(HunterAttribute).where(HunterAttribute.profile_id == user_id)
    attributes = db.execute(stmt_attrs).scalars().all()
    
    attributes_score = 0
    for attr in attributes:
        weight = POWER_WEIGHTS.get(attr.name.lower(), 10)
        attributes_score += attr.current_value * weight

    # 2. Add Level Bonus
    level_bonus = profile.level * 20

    # 3. Add Equipped Gear Bonus
    stmt_gear = select(func.sum(InventoryItem.power_bonus)).where(
        InventoryItem.user_id == user_id,
        InventoryItem.is_equipped == True
    )
    gear_bonus_result = db.execute(stmt_gear).scalar()
    gear_bonus = int(gear_bonus_result) if gear_bonus_result is not None else 0

    # 4. Save and return total score
    total_power = attributes_score + level_bonus + gear_bonus
    profile.power_score = total_power
    db.add(profile)
    db.flush()
    
    return total_power
