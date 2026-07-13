import pytest
import uuid
from fastapi import status
from app.core.events import DomainEvent, event_bus
from app.models.user import User, Profile, Achievement, HunterAchievement
from app.services.gamification_service import AchievementEngine, DashboardService


def test_xp_and_level_progression(db_session) -> None:
    # 1. Seed achievements
    AchievementEngine.seed_achievements(db_session)
    
    # Create test user
    from app.models.user import User, UserRole, Profile
    user = User(
        username="jinwoo_test",
        email="jinwoo@test.com",
        hashed_password="hashed_placeholder_pw",
        role=UserRole.PLAYER,
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(
        user_id=user.id,
        level=1,
        xp=0,
        rank="E",
        strength=10,
        agility=10,
        vitality=10,
        intelligence=10,
        sense=10,
        discipline=10,
        knowledge=10,
        charisma=10,
    )
    db_session.add(profile)
    db_session.commit()

    # 2. Publish activity completion event (workout_completed)
    event = DomainEvent(
        event_type="workout_completed",
        user_id=str(user.id),
        data={"xp_reward": 150, "gold_reward": 50, "activity_name": "Daily Pushups"}
    )
    event_bus.publish(db_session, event)
    
    # Clear session and fetch fresh state
    db_session.expire_all()
    profile = db_session.get(Profile, user.id)
    assert profile is not None
    
    # XP required for level 1 -> level 2 is 100.
    # User gets 150. Level is 2, remaining XP is 50.
    # Unlocking "First Step" achievement awards another 50 XP, giving a total of 100 XP.
    assert profile.level == 2
    assert profile.xp == 100
    assert profile.gold == 50
    assert profile.stat_points == 5  # Got 5 unspent points

    # Check that "First Step" achievement was unlocked
    from sqlalchemy import select
    stmt = select(HunterAchievement).where(HunterAchievement.hunter_id == user.id)
    ha_list = db_session.execute(stmt).scalars().all()
    assert len(ha_list) >= 1


def test_spend_attribute_points_and_rank_shift(client, db_session) -> None:
    # Seed achievements
    AchievementEngine.seed_achievements(db_session)

    # Register & login
    payload = {
        "username": "rank_hunter",
        "email": "rank@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res = client.post("/api/v1/auth/login", data={"username": "rank_hunter", "password": "SecurePassword123"})
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Verify initial dashboard
    res_dash = client.get("/api/v1/hunter/dashboard", headers=headers)
    assert res_dash.status_code == status.HTTP_200_OK
    assert res_dash.json()["rank"] == "E"
    assert res_dash.json()["unspent_points"] == 0

    # Let's manually award level ups to get stat points to spend
    from app.models.user import User
    from sqlalchemy import select
    user = db_session.execute(select(User).where(User.username == "rank_hunter")).scalar_one()
    user.profile.stat_points = 300  # Give plenty of points
    db_session.commit()

    # Spend points to trigger Rank Shift (Total attributes >= 320 for Rank S)
    # Initial stats are 10 each, total sum = 80.
    # Let's add 250 points across stats
    spend_payload = {
        "strength": 50,
        "agility": 50,
        "vitality": 50,
        "intelligence": 50,
        "sense": 50,
    }
    res_spend = client.post("/api/v1/hunter/attributes/spend", json=spend_payload, headers=headers)
    assert res_spend.status_code == status.HTTP_200_OK
    assert res_spend.json()["status"] == "success"
    
    # Get dashboard to verify S-Rank update and achievements
    res_dash2 = client.get("/api/v1/hunter/dashboard", headers=headers)
    assert res_dash2.json()["rank"] == "S"
    # Starting with 300, spending 250 leaves 50.
    # Unlocking Elite Attributes (200 XP) and S-Rank Legend (500 XP) awards 700 XP in total.
    # This XP triggers two level-ups (Level 1 -> 3), awarding 10 extra stat points (5 per level).
    # Total unspent points = 50 + 10 = 60.
    assert res_dash2.json()["unspent_points"] == 60
    
    
    # Achievements should contain "S-Rank Legend"
    unlocked_names = [a["name"] for a in res_dash2.json()["unlocked_achievements"]]
    assert "S-Rank Legend" in unlocked_names
    assert "Elite Attributes" in unlocked_names


def test_session_management_endpoints(client) -> None:
    # Register & Login
    payload = {
        "username": "device_hunter",
        "email": "device@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res1 = client.post(
        "/api/v1/auth/login", 
        data={"username": "device_hunter", "password": "SecurePassword123"},
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0"}
    )
    token1 = login_res1.json()["access_token"]
    refresh1 = login_res1.json()["refresh_token"]

    # Login 2nd device
    login_res2 = client.post(
        "/api/v1/auth/login", 
        data={"username": "device_hunter", "password": "SecurePassword123"},
        headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari/605.1"}
    )
    token2 = login_res2.json()["access_token"]

    # Get active sessions using token2
    headers2 = {"Authorization": f"Bearer {token2}"}
    res_sessions = client.get("/api/v1/users/sessions", headers=headers2)
    assert res_sessions.status_code == status.HTTP_200_OK
    sessions_list = res_sessions.json()
    assert len(sessions_list) >= 2
    
    # Verify User Agent tracking details
    os_list = [s["os"] for s in sessions_list]
    browser_list = [s["browser"] for s in sessions_list]
    assert "Windows" in os_list
    assert "iOS" in os_list
    assert "Chrome" in browser_list
    assert "Safari" in browser_list

    # Find the session ID for device 1
    session1_id = None
    for s in sessions_list:
        if s["os"] == "Windows":
            session1_id = s["id"]
            break
            
    assert session1_id is not None

    # Test revoke specific session (revoke session for device 1)
    res_revoke = client.delete(f"/api/v1/users/sessions/{session1_id}", headers=headers2)
    assert res_revoke.status_code == status.HTTP_200_OK

    # Try to refresh device 1 token, should fail now
    res_refresh = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh1})
    assert res_refresh.status_code == status.HTTP_401_UNAUTHORIZED


def test_change_password(client) -> None:
    # Register & Login
    payload = {
        "username": "password_hunter",
        "email": "pw@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res = client.post("/api/v1/auth/login", data={"username": "password_hunter", "password": "SecurePassword123"})
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Change password
    change_payload = {
        "current_password": "SecurePassword123",
        "new_password": "NewSecurePassword456"
    }
    res_change = client.post("/api/v1/users/change-password", json=change_payload, headers=headers)
    assert res_change.status_code == status.HTTP_200_OK
    assert res_change.json()["status"] == "success"

    # Verify old password fails login
    login_fail = client.post("/api/v1/auth/login", data={"username": "password_hunter", "password": "SecurePassword123"})
    assert login_fail.status_code == status.HTTP_401_UNAUTHORIZED

    # Verify new password succeeds
    login_success = client.post("/api/v1/auth/login", data={"username": "password_hunter", "password": "NewSecurePassword456"})
    assert login_success.status_code == status.HTTP_200_OK
