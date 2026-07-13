import uuid
from datetime import datetime, timezone, date
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.user import Profile, DailyProgress


def trigger_daily_reset(db: Session, user_id: uuid.UUID) -> dict:
    """
    Checks and runs the midnight daily progress reset logic.
    Manages user streak counts and awards active daily XP multipliers.
    """
    profile = db.get(Profile, user_id)
    if not profile:
        return {"streak": 0, "xp_multiplier": 1.0}

    today_date = date.today()
    
    # 1. Fetch today's progress log
    stmt_today = select(DailyProgress).where(
        DailyProgress.user_id == user_id,
        DailyProgress.date == today_date
    )
    today_progress = db.execute(stmt_today).scalar_one_or_none()

    if today_progress:
        return {
            "streak": profile.streak,
            "xp_multiplier": 1.2 if profile.streak > 3 else 1.0,
            "today_completed": today_progress.is_completed,
        }

    # 2. Check yesterday's completion status to keep or break streak
    yesterday_date = today_date - timedelta(days=1) if 'timedelta' in globals() else date.today()
    # Simple import
    from datetime import timedelta
    yesterday_date = today_date - timedelta(days=1)
    
    stmt_yesterday = select(DailyProgress).where(
        DailyProgress.user_id == user_id,
        DailyProgress.date == yesterday_date
    )
    yesterday_progress = db.execute(stmt_yesterday).scalar_one_or_none()

    if yesterday_progress and yesterday_progress.is_completed:
        # Increment streak
        profile.streak += 1
    else:
        # Reset streak to 1 (or 0 if they missed it)
        profile.streak = 1

    # Create new daily progress log for today
    today_progress = DailyProgress(
        user_id=user_id,
        date=today_date,
        streak_count=profile.streak,
        is_completed=False,
        created_at=datetime.now(timezone.utc),
    )
    db.add(today_progress)
    db.add(profile)
    db.flush()

    return {
        "streak": profile.streak,
        "xp_multiplier": 1.2 if profile.streak >= 3 else 1.0,
        "today_completed": False,
    }
