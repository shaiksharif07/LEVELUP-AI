import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.dungeon_engine import (
    DungeonEngine,
    RaidExpiredException,
)
from app.models.dungeon import (
    DungeonInstance,
    DungeonInstanceStatus,
    DungeonRaid,
    DungeonRaidStatus,
    DungeonTemplate,
)
from app.models.user import (
    HunterAttribute,
    HunterRank,
    InventoryItem,
    ItemType,
    Profile,
    User,
)
from app.policies.dungeon_access_policy import DungeonAccessPolicy
from app.repositories.dungeon_raid_repository import SQLAlchemyDungeonRaidRepository
from app.repositories.dungeon_repository import SQLAlchemyDungeonRepository
from app.services.dungeon_service import (
    DungeonMaintenanceService,
)


# =====================================================================
# HELPER AUTH & SEED FUNCTIONS
# =====================================================================
def _get_auth_headers(client, username="jinwoo_dungeon") -> dict:
    payload = {
        "username": username,
        "email": f"{username}@levelup.ai",
        "password": "SecurePassword123",
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res = client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": "SecurePassword123"},
    )
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_hunter_attributes(db_session, user_id: uuid.UUID):
    existing = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user_id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing:
            db_session.add(HunterAttribute(profile_id=user_id, name=name, current_value=10))
    db_session.commit()


# =====================================================================
# UNIT TESTS
# =====================================================================
def test_dungeon_access_policy():
    policy = DungeonAccessPolicy()

    # D-Rank Hunter eligibility check
    profile = Profile(user_id=uuid.uuid4(), power_score=1100)  # Rank D (power score 1100)
    
    # Template requiring E Rank -> allowed
    t1 = DungeonTemplate(
        title="E-Rank Gate",
        description="Easy",
        rank_requirement=HunterRank.E,
        time_limit_seconds=600,
        base_xp=10,
        base_gold=10,
        boss_name="Goblin",
    )
    decision = policy.can_access(profile, t1)
    assert decision.allowed is True
    assert decision.current_rank == HunterRank.D
    assert decision.required_rank == HunterRank.E

    # Template requiring A Rank -> blocked
    t2 = DungeonTemplate(
        title="A-Rank Gate",
        description="Very Hard",
        rank_requirement=HunterRank.A,
        time_limit_seconds=1200,
        base_xp=500,
        base_gold=500,
        boss_name="Orc Lord",
    )
    decision2 = policy.can_access(profile, t2)
    assert decision2.allowed is False
    assert decision2.current_rank == HunterRank.D
    assert decision2.required_rank == HunterRank.A
    assert decision2.reason is not None
    assert "Access Denied" in decision2.reason


def test_dungeon_engine_lifecycle():
    engine = DungeonEngine()
    
    # 1. Setup entities
    template = DungeonTemplate(
        id=uuid.uuid4(),
        title="C-Rank Dungeon",
        description="Mid difficulty",
        rank_requirement=HunterRank.C,
        time_limit_seconds=1800,
        base_xp=50,
        base_gold=50,
        boss_name="Spider",
    )
    instance = DungeonInstance(
        id=uuid.uuid4(),
        template_id=template.id,
        status=DungeonInstanceStatus.OPEN,
        template=template,
    )
    hunter_id = uuid.uuid4()
    start_time = datetime.now(timezone.utc)

    # 2. Start Raid
    res = engine.start_raid(instance, hunter_id, start_time)
    assert res.success is True
    raid = res.entity
    assert raid.status == DungeonRaidStatus.ACTIVE
    assert raid.started_at == start_time
    assert raid.expires_at == start_time + timedelta(seconds=1800)
    assert len(res.events) == 1
    assert res.events[0].event_type.value == "dungeon_raid_started"

    # 3. Complete Raid (valid time)
    comp_time = start_time + timedelta(seconds=900)
    res_comp = engine.complete_raid(raid, comp_time)
    assert res_comp.success is True
    assert raid.status == DungeonRaidStatus.COMPLETED
    assert raid.completed_at == comp_time
    assert len(res_comp.events) == 1
    assert res_comp.events[0].event_type.value == "dungeon_raid_completed"

    # 4. Finalize Rewards
    reward_context = {
        "base_xp": 50,
        "base_gold": 50,
        "difficulty_multiplier": 1.6,
        "streak_multiplier": 1.0,
        "event_multiplier": 1.0,
        "final_xp": 80,
        "final_gold": 50,
    }
    res_rew = engine.finalize_rewards(raid, reward_context)
    assert res_rew.success is True
    assert raid.status == DungeonRaidStatus.REWARDED
    assert raid.reward_context == reward_context
    assert len(res_rew.events) == 1
    assert res_rew.events[0].event_type.value == "dungeon_raid_rewarded"


def test_dungeon_engine_expiration_fail():
    engine = DungeonEngine()
    
    template = DungeonTemplate(
        id=uuid.uuid4(),
        title="Dungeon Quick",
        description="Fast test",
        rank_requirement=HunterRank.E,
        time_limit_seconds=10,
        base_xp=10,
        base_gold=10,
        boss_name="Goblin Scout",
    )
    instance = DungeonInstance(
        id=uuid.uuid4(),
        template_id=template.id,
        status=DungeonInstanceStatus.OPEN,
        template=template,
    )
    hunter_id = uuid.uuid4()
    start_time = datetime.now(timezone.utc)

    res = engine.start_raid(instance, hunter_id, start_time)
    raid = res.entity

    # Try completing past expires_at -> fails with RaidExpiredException, shifts status to FAILED
    with pytest.raises(RaidExpiredException):
        engine.complete_raid(raid, start_time + timedelta(seconds=11))
    
    assert raid.status == DungeonRaidStatus.FAILED


# =====================================================================
# INTEGRATION TESTS & API FLOWS
# =====================================================================
def test_dungeon_flow_integration(client, db_session):
    headers = _get_auth_headers(client, "test_hunter_dungeon")
    
    # Fetch user & seed hunter attributes
    user = db_session.execute(select(User).where(User.username == "test_hunter_dungeon")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    # 1. Create a DungeonTemplate and DungeonInstance
    template = DungeonTemplate(
        title="Gate of Shadows",
        description="Dark energy surrounds this gate.",
        rank_requirement=HunterRank.E,
        time_limit_seconds=1200,
        base_xp=100,
        base_gold=150,
        boss_name="Baruka",
    )
    db_session.add(template)
    db_session.commit()

    instance = DungeonInstance(
        template_id=template.id,
        status=DungeonInstanceStatus.OPEN,
    )
    db_session.add(instance)
    db_session.commit()

    # 2. Verify /dungeons list (returns empty because no key exists)
    # Wait, the eligible list depends on access policy, NOT key presence (as per Separation of Bounded Contexts).
    # Eligibility list lists gates where rank requirement is met.
    # User defaults to rank E. So they should see 1 eligible gate.
    list_res = client.get("/api/v1/dungeons", headers=headers)
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert list_res.json()[0]["id"] == str(instance.id)

    # 3. Add E-Rank dungeon key to inventory
    key_item = InventoryItem(
        user_id=user.id,
        item_name="Dungeon Key (E)",
        item_type=ItemType.KEY,
        quantity=1,
        properties={"dungeon_rank": "E"},
    )
    db_session.add(key_item)
    db_session.commit()

    # 4. Start Raid
    start_res = client.post(f"/api/v1/dungeons/raid/{instance.id}", headers=headers)
    assert start_res.status_code == 201
    raid_data = start_res.json()
    assert raid_data["status"] == "ACTIVE"
    assert raid_data["remaining_seconds"] > 0
    raid_id = raid_data["id"]

    # Verify inventory key is consumed
    db_session.expire_all()
    keys_after = db_session.execute(
        select(InventoryItem).where(InventoryItem.user_id == user.id, InventoryItem.item_type == ItemType.KEY)
    ).scalars().all()
    assert len(keys_after) == 0

    # 5. Check active raid endpoint
    active_res = client.get("/api/v1/dungeons/raid/active", headers=headers)
    assert active_res.status_code == 200
    assert active_res.json()["id"] == raid_id

    # 6. Complete Raid and verify immediate rewards
    complete_res = client.post(f"/api/v1/dungeons/raid/{raid_id}/complete", headers=headers)
    assert complete_res.status_code == 200
    comp_data = complete_res.json()
    assert comp_data["status"] == "REWARDED"
    assert comp_data["reward_context"]["final_xp"] > 0

    # Verify user profile XP and Gold incremented
    db_session.expire_all()
    profile = db_session.get(Profile, user.id)
    assert profile is not None
    assert profile.level == 2
    assert profile.gold > 0

    # 7. Check history page
    hist_res = client.get("/api/v1/dungeons/raid/history", headers=headers)
    assert hist_res.status_code == 200
    hist_data = hist_res.json()
    assert hist_data["total"] == 1
    assert hist_data["items"][0]["status"] == "REWARDED"


def test_active_raid_partial_index(client, db_session):
    headers = _get_auth_headers(client, "multi_raid_hunter")
    user = db_session.execute(select(User).where(User.username == "multi_raid_hunter")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    template = DungeonTemplate(
        title="Double Gate A",
        description="Double trouble",
        rank_requirement=HunterRank.E,
        time_limit_seconds=1200,
        base_xp=10,
        base_gold=10,
        boss_name="Rat",
    )
    db_session.add(template)
    db_session.commit()

    instance1 = DungeonInstance(template_id=template.id, status=DungeonInstanceStatus.OPEN)
    instance2 = DungeonInstance(template_id=template.id, status=DungeonInstanceStatus.OPEN)
    db_session.add_all([instance1, instance2])
    db_session.commit()

    # Add 2 keys
    key_item = InventoryItem(
        user_id=user.id,
        item_name="Dungeon Key",
        item_type=ItemType.KEY,
        quantity=2,
        properties={"dungeon_rank": "E"},
    )
    db_session.add(key_item)
    db_session.commit()

    # Start first raid -> succeeds
    res1 = client.post(f"/api/v1/dungeons/raid/{instance1.id}", headers=headers)
    assert res1.status_code == 201

    # Start second raid -> fails (ActiveRaidExistsException)
    res2 = client.post(f"/api/v1/dungeons/raid/{instance2.id}", headers=headers)
    assert res2.status_code == 400
    assert "active dungeon raid" in res2.json()["message"].lower()

    # Verify Database Constraint level enforcement
    # Direct database insertion of two active raids for same hunter should raise IntegrityError due to partial index
    db_session.rollback()
    db_session.add(
        DungeonRaid(
            hunter_id=user.id,
            instance_id=instance2.id,
            status=DungeonRaidStatus.ACTIVE,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_dungeon_maintenance_service_expiration(db_session):
    # Setup test entities
    user = User(username="expire_hunter", email="expire@levelup.ai", hashed_password="pw")
    db_session.add(user)
    db_session.commit()
    _seed_hunter_attributes(db_session, user.id)

    template = DungeonTemplate(
        title="Gate of Timeout",
        description="Slow raid",
        rank_requirement=HunterRank.E,
        time_limit_seconds=10,
        base_xp=10,
        base_gold=10,
        boss_name="Snail",
    )
    db_session.add(template)
    db_session.commit()

    instance = DungeonInstance(template_id=template.id, status=DungeonInstanceStatus.OPEN)
    db_session.add(instance)
    db_session.commit()

    # Start a raid manually, with past expires_at
    raid = DungeonRaid(
        hunter_id=user.id,
        instance_id=instance.id,
        status=DungeonRaidStatus.ACTIVE,
        started_at=datetime.now(timezone.utc) - timedelta(seconds=20),
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
    )
    db_session.add(raid)
    db_session.commit()

    # Run maintenance expiration service
    uow = SQLAlchemyUnitOfWork(db_session)
    maintenance = DungeonMaintenanceService(
        dungeon_repository=SQLAlchemyDungeonRepository(),
        dungeon_raid_repository=SQLAlchemyDungeonRaidRepository(),
        dungeon_engine=DungeonEngine(),
    )
    processed = maintenance.expire_raids(uow)
    assert processed == 1

    # Verify raid status shifted to FAILED and instance status to EXPIRED
    db_session.expire_all()
    assert raid.status == DungeonRaidStatus.FAILED
    assert raid.instance.status == DungeonInstanceStatus.EXPIRED


def test_rollback_on_missing_key(client, db_session):
    headers = _get_auth_headers(client, "nokey_hunter")
    user = db_session.execute(select(User).where(User.username == "nokey_hunter")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    template = DungeonTemplate(
        title="Gate of Unlocks",
        description="Requires key",
        rank_requirement=HunterRank.E,
        time_limit_seconds=1200,
        base_xp=10,
        base_gold=10,
        boss_name="Keykeeper",
    )
    db_session.add(template)
    db_session.commit()

    instance = DungeonInstance(template_id=template.id, status=DungeonInstanceStatus.OPEN)
    db_session.add(instance)
    db_session.commit()

    # Start raid without key -> fails HTTP 400
    res = client.post(f"/api/v1/dungeons/raid/{instance.id}", headers=headers)
    assert res.status_code == 400
    assert "dungeon key" in res.json()["message"].lower()

    # Verify no active raid is created in database
    db_session.expire_all()
    raids = db_session.execute(select(DungeonRaid).where(DungeonRaid.hunter_id == user.id)).scalars().all()
    assert len(raids) == 0
    assert instance.status == DungeonInstanceStatus.OPEN
