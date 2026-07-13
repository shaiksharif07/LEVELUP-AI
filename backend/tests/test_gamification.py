import pytest
from datetime import datetime, timezone, date
from fastapi import status
from sqlalchemy import select

from app.models.user import (
    User,
    Profile,
    HunterAttribute,
    InventoryItem,
    ItemType,
    HunterRank,
    HunterClass,
    HunterStatus,
    TimelineEventType,
    XPHistory,
    HunterTimeline,
    Notification,
)
from app.engines.achievement_engine import seed_achievements
from app.engines.xp_engine import get_today_xp
from app.engines.power_engine import calculate_power_score
from app.engines.rank_engine import resolve_rank, get_next_rank_progress
from app.engines.system_engine import trigger_daily_reset
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.events.event_bus import event_bus


def test_seed_achievements_engine(db_session) -> None:
    # Seed achievements and verify they exist in the DB
    seed_achievements(db_session)
    
    # Verify count and names
    stmt = select(User).limit(1)  # simple query
    # Check achievements
    from app.models.user import Achievement
    achievements = db_session.execute(select(Achievement)).scalars().all()
    assert len(achievements) >= 4
    names = [a.name for a in achievements]
    assert "First Step" in names
    assert "S-Rank Legend" in names


def test_xp_level_up_and_event_subscribers_cascade(client, db_session) -> None:
    # 1. Seed achievements
    seed_achievements(db_session)

    # 2. Register & Login a user
    payload = {
        "username": "jinwoo",
        "email": "shadowmonarch@levelup.ai",
        "password": "SecurePassword123"
    }
    register_res = client.post("/api/v1/auth/register", json=payload)
    assert register_res.status_code == status.HTTP_201_CREATED
    
    login_res = client.post("/api/v1/auth/login", data={"username": "jinwoo", "password": "SecurePassword123"})
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Fetch User from database
    user = db_session.execute(select(User).where(User.username == "jinwoo")).scalar_one()

    # Verify initial dashboard
    res_dash1 = client.get("/api/v1/hunter/dashboard", headers=headers)
    assert res_dash1.status_code == status.HTTP_200_OK
    dash_data = res_dash1.json()
    assert dash_data["level"] == 1
    assert dash_data["power_score"] == 830  # Weighted stats total: 810 + Level 1 * 20 = 830
    assert dash_data["rank"] == "E"
    assert dash_data["class_type"] == "Warrior"
    assert len(dash_data["attributes"]) == 8

    # 3. Publish activity completion event (workout_completed) awarding 200 XP and 50 Gold
    event = DomainEvent(
        event_type=EventType.WORKOUT_COMPLETED,
        user_id=user.id,
        source="Daily Pushups",
        data={"xp_reward": 200, "gold_reward": 50, "activity_name": "Daily Pushups Routine"}
    )
    event_bus.publish(db_session, event)
    db_session.commit()

    # Clear session to fetch fresh state
    db_session.expire_all()

    # 4. Verify XP gain and level progress cascade on dashboard
    res_dash2 = client.get("/api/v1/hunter/dashboard", headers=headers)
    dash_data2 = res_dash2.json()
    
    # Initial level is 1. Required XP for level 1 -> 2 is 100.
    # Level 2 required XP -> 3 is 282.
    # Total XP gained: 200 (workout) + 50 (unlock of "First Step" achievement which triggers automatically) = 250 XP.
    # Level should be 2. XP remaining: 250 - 100 = 150 XP.
    assert dash_data2["level"] == 2
    assert dash_data2["xp"] == 150
    assert dash_data2["gold"] == 50
    assert dash_data2["today_xp"] == 250  # 200 from workout + 50 from achievement
    
    # Assert timeline entry created
    timeline_titles = [t["title"] for t in dash_data2["timeline"]]
    assert "Completed Daily Pushups Routine" in timeline_titles
    assert "Reached Level 2" in timeline_titles
    assert "Unlocked Achievement: First Step" in timeline_titles

    # Assert notification generated
    notifications = [n["message"] for n in dash_data2["notifications"]]
    assert any("levelled up" in msg for msg in notifications)
    assert any("First Step" in msg for msg in notifications)


def test_attribute_spending_power_score_and_rank_shifts(client, db_session) -> None:
    seed_achievements(db_session)
    
    payload = {
        "username": "cha_hae_in",
        "email": "cha@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res = client.post("/api/v1/auth/login", data={"username": "cha_hae_in", "password": "SecurePassword123"})
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Fetch Profile and manually grant 300 stat points
    user = db_session.execute(select(User).where(User.username == "cha_hae_in")).scalar_one()
    profile = db_session.get(Profile, user.id)
    profile.stat_points = 300
    db_session.commit()

    # Spend points across stats
    # Initial: 10 each -> total 80 stats.
    # Spend 50 on Strength, 50 on Agility, 50 on Vitality, 50 on Intelligence, 50 on Perception
    # Total spent: 250 points. Attributes sum = 80 + 250 = 330.
    # Level 1 * 20 = 20.
    # Expected Power Score: 330 * 10 = 3300 + 20 = 3320.
    spend_payload = {
        "strength": 50,
        "agility": 50,
        "vitality": 50,
        "intelligence": 50,
        "perception": 50,
    }
    spend_res = client.post("/api/v1/hunter/attributes/spend", json=spend_payload, headers=headers)
    assert spend_res.status_code == status.HTTP_200_OK

    # Fetch dashboard to verify Rank shift and dynamic Progress calculation
    res_dash = client.get("/api/v1/hunter/dashboard", headers=headers)
    dash_data = res_dash.json()
    
    # Expected Power Score is 3330 -> Rank A (3000 to 3999 range)
    assert dash_data["power_score"] == 3330
    assert dash_data["rank"] == "A"
    
    # Progress towards next rank (Rank S at 4000)
    # Range is 3000 to 4000. Progress = (3330 - 3000) / 1000 * 100 = 33%
    assert dash_data["next_rank_progress"] == 33.0


def test_unified_inventory_items_gearing(client, db_session) -> None:
    payload = {
        "username": "woo_jinchul",
        "email": "jinchul@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res = client.post("/api/v1/auth/login", data={"username": "woo_jinchul", "password": "SecurePassword123"})
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    user = db_session.execute(select(User).where(User.username == "woo_jinchul")).scalar_one()

    # Award custom items via Reward Engine
    from app.engines import award_item
    item_weapon = award_item(db_session, user.id, "Knight's Killer", ItemType.WEAPON, rarity="Rare", power_bonus=150)
    # Equip the weapon
    item_weapon.is_equipped = True
    db_session.commit()

    # Recalculate power score to ensure item bonus is included
    calculate_power_score(db_session, user.id)
    db_session.commit()

    # Fetch dashboard to verify equipment and updated power score
    res_dash = client.get("/api/v1/hunter/dashboard", headers=headers)
    dash_data = res_dash.json()
    
    # Base power score (830) + Weapon power bonus (150) = 980
    assert dash_data["power_score"] == 980
    assert len(dash_data["inventory"]) == 1
    assert dash_data["inventory"][0]["item_name"] == "Knight's Killer"
    assert dash_data["inventory"][0]["is_equipped"] is True


def test_system_engine_daily_resets(db_session) -> None:
    # Setup user
    user = User(username="daily_hunter", email="daily@levelup.ai", hashed_password="fake")
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=1, streak=0, power_score=820)
    db_session.add(profile)
    db_session.flush()

    # Seed initial attributes for power score queries
    from app.models.user import HunterAttribute
    for name in ["strength", "agility", "vitality", "intelligence", "perception", "discipline", "knowledge", "charisma"]:
        db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.commit()

    # Trigger daily reset for the first time
    res1 = trigger_daily_reset(db_session, user.id)
    assert res1["streak"] == 1
    assert res1["xp_multiplier"] == 1.0

    # Manually mock completion of today's quest
    from app.models.user import DailyProgress
    stmt = select(DailyProgress).where(DailyProgress.user_id == user.id)
    progress = db_session.execute(stmt).scalars().all()
    for p in progress:
        p.is_completed = True
    db_session.commit()

    # Force date shift yesterday to trigger consecutive reset
    # (Engine triggers check and updates streak on day transition)
    # We will trigger the daily reset again simulating a new day date shift
    from unittest.mock import patch
    import datetime
    future_date = date.today() + datetime.timedelta(days=1)
    with patch("app.engines.system_engine.date") as mock_date:
        mock_date.today.return_value = future_date
        res2 = trigger_daily_reset(db_session, user.id)
        assert res2["streak"] == 2
