"""Reliability regression tests for Phase D (DEF-12, DEF-13, DEF-15, DEF-17)."""

import random
import uuid
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import _in_memory_limits, reset_rate_limits
from app.core.security import (
    get_password_hash,
    is_access_token_revoked,
    revoke_access_token_jti,
)
from app.engines.combat_engine import CombatEngine, CombatParticipant
from app.engines.loot_engine import LootEngine
from app.main import app
from app.models.equipment import (
    EquipmentSlot,
    ItemTemplate,
    LootDropRule,
    LootTable,
    Rarity,
)
from app.models.item import ItemCategory
from app.models.user import HunterRank, ItemType, Profile, User, UserRole


def test_def12_rate_limiter_redis_and_bounded_fallback():
    """Verify RateLimiter uses bounded memory fallback when Redis is unavailable."""
    from app.core import rate_limit

    reset_rate_limits()
    req = MagicMock()
    req.client.host = "10.0.0.1"
    req.url.path = "/test-limit"

    limiter = rate_limit.RateLimiter(limit=2, window_seconds=60)
    with patch.object(rate_limit.settings, "ENV", "production"), patch.object(
        rate_limit, "get_redis_client", side_effect=ConnectionError("no redis")
    ):
        limiter(req)
        limiter(req)
        import pytest

        from app.core.exceptions import RateLimitException

        with pytest.raises(RateLimitException) as exc_info:
            limiter(req)
        assert exc_info.value.code == "RATE_LIMIT_EXCEEDED"

    # Verify Redis path returns allowed/denied without touching fallback dict
    reset_rate_limits()
    mock_pipe = MagicMock()
    mock_pipe.execute.return_value = (1, 60)
    mock_redis = MagicMock()
    mock_redis.pipeline.return_value = mock_pipe
    with patch.object(rate_limit.settings, "ENV", "production"), patch.object(
        rate_limit, "get_redis_client", return_value=mock_redis
    ):
        limiter(req)
    assert len(_in_memory_limits) == 0


def test_def13_isolated_rng_does_not_mutate_global_random_state():
    """LootEngine and CombatEngine with rng_seed must not mutate Python's global random state."""
    random.seed(12345)
    expected_next = random.random()

    random.seed(12345)
    attacker = CombatParticipant("A", 100, 50, 20, 20, 0.9, 0.05, 0.25, 2.0)
    defender = CombatParticipant("B", 80, 40, 20, 20, 0.9, 0.05, 0.1, 1.5)
    r1 = CombatEngine().execute_combat_round(attacker, defender, rng_seed=42)
    r2 = CombatEngine().execute_combat_round(attacker, defender, rng_seed=42)
    assert r1.data == r2.data

    tpl = ItemTemplate(
        name="Seeded Blade",
        description="desc",
        category=ItemCategory.WEAPON,
        item_type=ItemType.WEAPON,
        rarity=Rarity.RARE,
        slot=EquipmentSlot.WEAPON_MAIN,
        rank_requirement=HunterRank.E,
        level_requirement=1,
    )
    tbl = LootTable(name="Seeded Table", rank_requirement=HunterRank.E)
    tbl.drop_rules = [LootDropRule(drop_chance=0.5, min_quantity=1, max_quantity=3, item_template=tpl)]
    l1 = LootEngine().roll_loot(tbl, rng_seed=99)
    l2 = LootEngine().roll_loot(tbl, rng_seed=99)
    assert [(d.quantity, d.procedural_affixes) for d in (l1.data or [])] == [
        (d.quantity, d.procedural_affixes) for d in (l2.data or [])
    ]

    # Global RNG sequence MUST remain completely untouched!
    assert random.random() == expected_next


def test_def15_scheduler_controlled_lifespan():
    """Scheduler starts and stops cleanly only when ENABLE_SCHEDULER=True."""
    orig = settings.ENABLE_SCHEDULER
    try:
        settings.ENABLE_SCHEDULER = False
        with TestClient(app):
            pass

        settings.ENABLE_SCHEDULER = True
        with TestClient(app):
            assert hasattr(app.state, "scheduler")
            assert app.state.scheduler.is_running() is True
        assert app.state.scheduler.is_running() is False
    finally:
        settings.ENABLE_SCHEDULER = orig


def test_def17_logout_revokes_access_token_jti(client: TestClient, db_session: Session):
    """Revoked access token JTI must be rejected on protected endpoints after logout."""
    suffix = uuid.uuid4().hex[:8]
    email = f"revoke_{suffix}@levelup.ai"
    password = "StrongPassword123!"
    user = User(
        username=f"revoke_{suffix}",
        email=email,
        hashed_password=get_password_hash(password),
        role=UserRole.PLAYER,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(Profile(user_id=user.id, level=1, power_score=100))
    db_session.commit()

    login_res = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    )
    assert login_res.status_code == 200
    tokens = login_res.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    # Works before logout
    assert client.get("/api/v1/users/me", headers=headers).status_code == 200

    # Logout with both refresh token and Authorization Bearer access token
    logout_res = client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": tokens["refresh_token"]},
        headers=headers,
    )
    assert logout_res.status_code == 204

    # Access token MUST now be rejected (401)
    after_res = client.get("/api/v1/users/me", headers=headers)
    assert after_res.status_code == 401

    # Expired revocation entry cleans up cleanly
    revoke_access_token_jti("expired-jti", 1.0)
    assert is_access_token_revoked("expired-jti") is False
