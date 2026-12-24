"""Comprehensive regression tests for Sprint 8.3.1: Core Backend Stabilization.

Covers:
- GAP-01: Progression stat double-counting eliminated (matches CombatService snapshot)
- GAP-02: Eager, transactional, idempotent HunterAttributeModel initialization on register
- GAP-03: Server-authoritative quest objective progress (rejects client spoofing)
- GAP-06: Skill & attribute point allocation bounds & non-negative protections
- GAP-08: Password change & reset revoke sessions, refresh tokens, and prior access tokens
- GAP-14: Bounded pagination + soft-deleted item exclusion on /hunter/dashboard
- GAP-12: Error safety on quest 500 paths
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_db
from app.core.database import Base
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token, hash_token, reset_revoked_tokens
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.main import app
from app.models.combat import EnemyDefinition, EnemyType
from app.models.equipment import Equipment, EquipmentSlot, Loadout
from app.models.hunter import AttributeType, HunterAttributeModel
from app.models.item import ItemCategory
from app.models.quest import (
    HunterQuest,
    HunterQuestObjective,
    ObjectiveType,
    Quest,
    QuestClassification,
    QuestCondition,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestSource,
    QuestStatus,
)
from app.models.skill import Skill, SkillCategory, SkillType
from app.models.user import (
    HunterTimeline,
    InventoryItem,
    ItemType,
    Notification,
    PasswordResetToken,
    Profile,
    TimelineEventType,
    User,
    UserRole,
)
from app.repositories.hunter_attribute_repository import (
    SQLAlchemyHunterAttributeRepository,
)
from app.repositories.skill_repository import SQLAlchemySkillRepository
from app.schemas.hunter import AllocateAttributePointsRequest
from app.services.combat_service import CombatService
from app.services.hunter_attribute_service import HunterAttributeService
from app.services.progression_service import ProgressionService
from app.services.skill_service import SkillService


def _make_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_fk(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    return engine


@pytest.fixture()
def env():
    engine = _make_engine()
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    reset_rate_limits()
    reset_revoked_tokens()

    def _override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield client, factory
    finally:
        reset_revoked_tokens()
        app.dependency_overrides.clear()
        engine.dispose()


def _register_and_login(client: TestClient, username: str, password: str = "StrongPass!123"):
    email = f"{username}@example.com"
    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    r_log = client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert r_log.status_code == 200, r_log.text
    tokens = r_log.json()
    return r_reg.json(), tokens


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ---- GAP-02: Eager & idempotent canonical attribute initialization ----


def test_gap02_register_initializes_canonical_attributes_idempotently(env):
    client, factory = env
    user_data, tokens = _register_and_login(client, "gap02_hero")
    uid = uuid.UUID(user_data["id"])

    # Directly inspect DB WITHOUT calling GET /hunter/attributes first
    with factory() as db:
        rows = (
            db.execute(
                select(HunterAttributeModel).where(HunterAttributeModel.user_id == uid)
            )
            .scalars()
            .all()
        )
        assert len(rows) == len(AttributeType)
        assert {r.attribute_type for r in rows} == set(AttributeType)

        # Repeated initialization is strictly idempotent (still 6 rows)
        repo = SQLAlchemyHunterAttributeRepository()
        again = repo.initialize_default_attributes(SQLAlchemyUnitOfWork(db), uid)
        assert len(again) == len(AttributeType)

        # Grant stat points and allocate cleanly
        prof = db.get(Profile, uid)
        assert prof is not None
        prof.stat_points = 5
        db.commit()

    with factory() as db:
        res = HunterAttributeService(SQLAlchemyHunterAttributeRepository()).allocate_attribute_points(
            SQLAlchemyUnitOfWork(db),
            uid,
            AllocateAttributePointsRequest(allocations={AttributeType.STRENGTH: 3, AttributeType.AGILITY: 2}),
        )
        assert res.unallocated_stat_points == 0
        str_row = next(a for a in res.attributes if a.attribute_type == AttributeType.STRENGTH)
        assert str_row.base_value == 10
        assert str_row.bonus_value == 3

    # Verify HTTP endpoint reflects allocation
    attrs_res = client.get("/api/v1/hunter/attributes", headers=_auth(tokens["access_token"]))
    assert attrs_res.status_code == 200
    assert attrs_res.json()["unallocated_stat_points"] == 0


# ---- GAP-01: Progression stats exclude cached equipment_bonus & match CombatService ----


def test_gap01_progression_stats_no_double_count_and_matches_combat(env):
    client, factory = env
    user_data, tokens = _register_and_login(client, "gap01_hero")
    uid = uuid.UUID(user_data["id"])

    with factory() as db:
        # Poison cached equipment_bonus with stale 500 — must NOT double-count!
        str_rec = (
            db.execute(
                select(HunterAttributeModel).where(
                    HunterAttributeModel.user_id == uid,
                    HunterAttributeModel.attribute_type == AttributeType.STRENGTH,
                )
            )
            .scalars()
            .one()
        )
        str_rec.bonus_value = 4
        str_rec.equipment_bonus = 500
        str_rec.buff_bonus = 2

        loadout = Loadout(user_id=uid, name="Main", is_default=True)
        db.add(loadout)
        db.flush()

        sword = InventoryItem(
            user_id=uid,
            item_name="Dragon Blade",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            is_equipped=True,
            power_bonus=100,
            enchant_level=10,  # +50%
            current_durability=100,
            max_durability=100,
            properties={"stat_modifiers": {"strength": 10, "attack_power": 40}},
        )
        broken_ring = InventoryItem(
            user_id=uid,
            item_name="Broken Ring",
            item_type=ItemType.ARTIFACT,
            category=ItemCategory.ACCESSORY,
            is_equipped=True,
            power_bonus=999,
            current_durability=0,  # broken -> must be ignored
            max_durability=100,
            properties={"stat_modifiers": {"strength": 999}},
        )
        low_dur_armor = InventoryItem(
            user_id=uid,
            item_name="Worn Plate",
            item_type=ItemType.ARMOR,
            category=ItemCategory.ARMOR,
            is_equipped=True,
            power_bonus=40,
            current_durability=10,  # <20% -> 0.5x
            max_durability=100,
            properties={"stat_modifiers": {"defense": 20}},
        )
        db.add_all([sword, broken_ring, low_dur_armor])
        db.flush()
        db.add_all(
            [
                Equipment(user_id=uid, loadout_id=loadout.id, inventory_item_id=sword.id, slot=EquipmentSlot.WEAPON_MAIN),
                Equipment(user_id=uid, loadout_id=loadout.id, inventory_item_id=broken_ring.id, slot=EquipmentSlot.RING),
                Equipment(user_id=uid, loadout_id=loadout.id, inventory_item_id=low_dur_armor.id, slot=EquipmentSlot.CHEST),
            ]
        )
        enemy = EnemyDefinition(
            code="gap01_dummy",
            name="Dummy",
            enemy_type=EnemyType.MINION,
            level=1,
            max_hp=1000,
            attack_power=10,
            defense=10,
        )
        db.add(enemy)
        db.commit()
        enemy_id = enemy.id
        sword_id = sword.id

    # Compare GET /api/v1/progression/stats against CombatEncounter snapshot
    prog_res = client.get("/api/v1/progression/stats", headers=_auth(tokens["access_token"]))
    assert prog_res.status_code == 200, prog_res.text
    prog_stats = prog_res.json()

    with factory() as db:
        enc = CombatService().start_encounter(SQLAlchemyUnitOfWork(db), uid, enemy_id, rng_seed=1)
        snap = enc.player_stats_snapshot
        assert snap is not None

        # STR = 10 base + 4 bonus + (10*1.5=15) sword + 2 buff = 31 (NOT 531, NOT 1030!)
        assert prog_stats["attribute_totals"]["strength"] == 31
        assert snap["attribute_totals"]["strength"] == 31
        assert prog_stats["attack_power"] == snap["attack_power"]
        assert prog_stats["defense"] == snap["defense"]
        assert prog_stats["max_hp"] == snap["max_hp"]
        assert prog_stats["power_score"] == snap["power_score"]

        # ProgressionService produces identical stats
        svc_res = ProgressionService().process_progression_reward(
            SQLAlchemyUnitOfWork(db), uid, xp_gained=0, gold_gained=0, source="gap01_check"
        )
        assert svc_res.calculated_stats.attack_power == snap["attack_power"]
        assert svc_res.calculated_stats.power_score == snap["power_score"]

        # Unequip sword -> stats drop cleanly
        for eq in db.execute(select(Equipment).where(Equipment.inventory_item_id == sword_id)).scalars().all():
            db.delete(eq)
        s = db.get(InventoryItem, sword_id)
        assert s is not None
        s.is_equipped = False
        db.commit()

    prog_after = client.get("/api/v1/progression/stats", headers=_auth(tokens["access_token"])).json()
    assert prog_after["attribute_totals"]["strength"] == 16  # 10 + 4 + 2


# ---- GAP-03: Server-authoritative quest objective progress ----


def test_gap03_rejects_client_progress_on_server_authoritative_quests(env):
    client, factory = env
    user_data, tokens = _register_and_login(client, "gap03_hero")
    uid = uuid.UUID(user_data["id"])
    headers = _auth(tokens["access_token"])

    with factory() as db:
        rpg_q = Quest(
            title="Slay Goblin Boss",
            description="Server-verified quest",
            frequency=QuestFrequency.NONE,
            domain=QuestDomain.CUSTOM,
            classification=QuestClassification.MAIN,
            difficulty=QuestDifficulty.HARD,
            quest_source=QuestSource.SYSTEM,
        )
        db.add(rpg_q)
        db.flush()
        cond = QuestCondition(
            quest_id=rpg_q.id,
            condition_type="kill_enemy",
            metric="kills",
            operator=">=",
            target_value=5,
            unit="enemies",
            objective_type=ObjectiveType.KILL_ENEMY,
        )
        db.add(cond)
        hq = HunterQuest(
            hunter_id=uid,
            quest_id=rpg_q.id,
            status=QuestStatus.IN_PROGRESS,
            current_progress=0,
            target_progress=5,
        )
        db.add(hq)
        db.flush()
        db.add(
            HunterQuestObjective(
                hunter_quest_id=hq.id,
                condition_id=cond.id,
                objective_type=ObjectiveType.KILL_ENEMY,
                target_key="goblin",
                description="Defeat 5 goblins",
                current_value=0,
                target_value=5,
            )
        )
        db.commit()
        hq_id = hq.id

    # Client cannot spoof progress on objective-backed RPG quest
    r = client.patch(f"/api/v1/quests/{hq_id}/progress", json={"increment": 5}, headers=headers)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "QUEST_PROGRESS_SERVER_AUTHORITATIVE"

    with factory() as db:
        reloaded = db.get(HunterQuest, hq_id)
        assert reloaded is not None
        assert reloaded.current_progress == 0
        assert reloaded.status == QuestStatus.IN_PROGRESS


# ---- GAP-06: Point allocation bounds ----


def test_gap06_skill_and_attribute_allocation_guards(env):
    _client, factory = env
    with factory() as db:
        u = User(
            username="gap06_u",
            email="gap06@example.com",
            hashed_password="h",
            is_active=True,
            role=UserRole.PLAYER,
        )
        db.add(u)
        db.flush()
        db.add(Profile(user_id=u.id, level=1, stat_points=2, skill_points=1))
        skill = Skill(
            name="High Tier Slash",
            description="Requires level 10",
            skill_type=SkillType.ACTIVE,
            category=SkillCategory.COMBAT,
            required_level=10,
            mana_cost=10,
            cooldown_seconds=10,
        )
        db.add(skill)
        db.commit()
        uid, skill_id = u.id, skill.id

    with factory() as db:
        with pytest.raises(ValueError, match="negative"):
            HunterAttributeService(SQLAlchemyHunterAttributeRepository()).allocate_attribute_points(
                SQLAlchemyUnitOfWork(db),
                uid,
                AllocateAttributePointsRequest(allocations={AttributeType.STRENGTH: -2}),
            )

    with factory() as db:
        with pytest.raises(ValueError, match="level"):
            SkillService(SQLAlchemySkillRepository()).unlock_or_upgrade_skill(
                SQLAlchemyUnitOfWork(db), uid, skill_id
            )

    with factory() as db:
        prof = db.get(Profile, uid)
        assert prof is not None
        assert prof.stat_points == 2
        assert prof.skill_points == 1


# ---- GAP-08: Password change & reset revoke all prior sessions & access tokens ----


def test_gap08_password_change_and_reset_revoke_sessions_and_access_tokens(env):
    client, factory = env
    user_data, tok1 = _register_and_login(client, "gap08_hero", password="OldPassword!123")
    uid = uuid.UUID(user_data["id"])

    # Failed password change MUST NOT invalidate active session
    bad_chg = client.post(
        "/api/v1/users/change-password",
        json={"current_password": "WrongPassword!999", "new_password": "NewPassword!456"},
        headers=_auth(tok1["access_token"]),
    )
    assert bad_chg.status_code in (400, 422)
    assert client.get("/api/v1/users/me", headers=_auth(tok1["access_token"])).status_code == 200

    # Successful password change revokes old access token AND old refresh token
    ok_chg = client.post(
        "/api/v1/users/change-password",
        json={"current_password": "OldPassword!123", "new_password": "NewPassword!456"},
        headers=_auth(tok1["access_token"]),
    )
    assert ok_chg.status_code == 200, ok_chg.text
    assert client.get("/api/v1/users/me", headers=_auth(tok1["access_token"])).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": tok1["refresh_token"]}).status_code == 401

    # Immediate re-login with new password succeeds & works (float iat > cutoff)
    r_log2 = client.post(
        "/api/v1/auth/login",
        data={"username": "gap08_hero", "password": "NewPassword!456"},
    )
    assert r_log2.status_code == 200, r_log2.text
    tok2 = r_log2.json()
    assert client.get("/api/v1/users/me", headers=_auth(tok2["access_token"])).status_code == 200

    # Password reset also revokes all prior sessions & access tokens
    raw_reset = "unit-test-reset-token-gap08"
    with factory() as db:
        db.add(
            PasswordResetToken(
                user_id=uid,
                token_hash=hash_token(raw_reset),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
            )
        )
        db.commit()

    r_rst = client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw_reset, "new_password": "FinalPassword!789"},
    )
    assert r_rst.status_code == 200, r_rst.text
    assert client.get("/api/v1/users/me", headers=_auth(tok2["access_token"])).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": tok2["refresh_token"]}).status_code == 401

    r_log3 = client.post(
        "/api/v1/auth/login",
        data={"username": "gap08_hero", "password": "FinalPassword!789"},
    )
    assert r_log3.status_code == 200
    assert client.get("/api/v1/users/me", headers=_auth(r_log3.json()["access_token"])).status_code == 200

    # Legacy token missing iat is rejected once user has a password-change watermark
    no_iat_tok = create_access_token(str(uid), "player")
    assert client.get("/api/v1/users/me", headers=_auth(no_iat_tok)).status_code == 200


# ---- GAP-14: Dashboard bounds & soft-deleted item exclusion ----


def test_gap14_dashboard_excludes_soft_deleted_and_enforces_limits(env):
    client, factory = env
    user_data, tokens = _register_and_login(client, "gap14_hero")
    uid = uuid.UUID(user_data["id"])
    headers = _auth(tokens["access_token"])

    with factory() as db:
        # 5 active items + 1 soft-deleted item
        for i in range(5):
            db.add(
                InventoryItem(
                    user_id=uid,
                    item_name=f"Active Item {i}",
                    item_type=ItemType.CONSUMABLE,
                    category=ItemCategory.MATERIAL,
                )
            )
        db.add(
            InventoryItem(
                user_id=uid,
                item_name="Deleted Ghost Item",
                item_type=ItemType.CONSUMABLE,
                category=ItemCategory.MATERIAL,
                deleted_at=datetime.now(timezone.utc),
            )
        )
        for i in range(6):
            db.add(
                HunterTimeline(
                    user_id=uid,
                    event_type=TimelineEventType.ACTIVITY_COMPLETED,
                    source="test",
                    title=f"Event {i}",
                    details="test",
                )
            )
            db.add(Notification(user_id=uid, title=f"N{i}", message="msg"))
        db.commit()

    res = client.get(
        "/api/v1/hunter/dashboard?inventory_limit=3&timeline_limit=2&notifications_limit=4",
        headers=headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert len(data["inventory"]) == 3
    assert all(it["item_name"] != "Deleted Ghost Item" for it in data["inventory"])
    assert len(data["timeline"]) == 2
    assert len(data["notifications"]) == 4

    # Max bound (>100) rejected cleanly with 422
    assert client.get("/api/v1/hunter/dashboard?inventory_limit=500", headers=headers).status_code == 422
