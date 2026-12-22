import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import HunterAttribute, Profile


def grow_attribute(
    db: Session,
    user_id: uuid.UUID,
    attribute_name: str,
    value: int,
    source: str,
) -> None:
    """
    Directly increments a specific hunter attribute and updates its log metadata.
    """
    stmt = select(HunterAttribute).where(
        HunterAttribute.profile_id == user_id,
        HunterAttribute.name == attribute_name.lower()
    )
    attr = db.execute(stmt).scalar_one_or_none()
    
    if attr:
        attr.current_value += value
        attr.last_updated = datetime.now(timezone.utc)
        attr.source_of_increase = source
        db.add(attr)
        db.flush()


def spend_attribute_points(
    db: Session,
    user_id: uuid.UUID,
    spend_dict: dict,
) -> None:
    """
    Validates and allocates unspent attribute points (level points) to core attributes.
    """
    profile = db.get(Profile, user_id)
    if not profile:
        raise ValueError("Profile not found.")

    total_spent = sum(spend_dict.values())
    if total_spent <= 0:
        raise ValueError("Must spend at least 1 point.")
    if total_spent > profile.stat_points:
        raise ValueError("Insufficient unspent attribute points.")

    for name, value in spend_dict.items():
        if value > 0:
            grow_attribute(
                db=db,
                user_id=user_id,
                attribute_name=name,
                value=value,
                source="Level Up Points"
            )

    profile.stat_points -= total_spent
    db.add(profile)
    db.flush()
