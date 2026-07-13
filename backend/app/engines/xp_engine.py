import math
import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app.models.user import XPHistory, Profile


def calculate_required_xp(level: int) -> int:
    """
    Returns the required XP to progress from the given level to the next.
    Formula: Required XP(L) = 100 * (L ^ 1.5)
    """
    if level < 1:
        return 100
    return int(100 * math.pow(level, 1.5))


def record_xp(
    db: Session,
    user_id: uuid.UUID,
    source: str,
    amount: int,
    multiplier: float = 1.0,
) -> int:
    """
    Logs an XP gain event in the xp_history table and returns the calculated total earned.
    """
    final_amount = int(amount * multiplier)
    
    xp_log = XPHistory(
        user_id=user_id,
        source=source,
        amount=final_amount,
        multiplier=multiplier,
        timestamp=datetime.now(timezone.utc),
    )
    db.add(xp_log)
    
    # Update profile's current XP
    profile = db.get(Profile, user_id)
    if profile:
        profile.xp += final_amount
        db.add(profile)
        
    db.flush()
    return final_amount


def get_today_xp(db: Session, user_id: uuid.UUID) -> int:
    """
    Calculates the total XP earned by the user today (since midnight UTC).
    """
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = (
        select(func.sum(XPHistory.amount))
        .where(XPHistory.user_id == user_id, XPHistory.timestamp >= today_start)
    )
    result = db.execute(stmt).scalar()
    return int(result) if result is not None else 0
