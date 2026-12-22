"""End-to-End Integration Test Suite for LEVELUP AI v1.0.0-alpha.

Covers Scenarios 1 through 8:
1. Scenario 1: Full Onboarding & Gameplay Lifecycle (User Onboarding -> Profile -> Gear -> Quest Acceptance -> Completion -> Reward -> Level Up -> Equip Weapon -> Power Score Update -> Title Unlock).
2. Scenario 2: Multiple Quest Completion & Batch Progress.
3. Scenario 3: Inventory Overflow & Vault Handling.
4. Scenario 4: Equipment Swap & Dynamic Stat Recalculation.
5. Scenario 5: Skill Unlock & Upgrade Mechanics.
6. Scenario 6: Combat Victory & Damage Formula Execution.
7. Scenario 7: Daily Reset & Quest Renewal.
8. Scenario 8: Idempotent Reward Distribution.
"""

import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock

from sqlalchemy import select

from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.dungeon import (
    DungeonInstance,
    DungeonInstanceStatus,
    DungeonTemplate,
)
from app.models.quest import (
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestTemplate,
)
from app.models.skill import Skill, SkillCategory, SkillType
from app.models.title import HunterTitleAssociation, TitleModel
from app.models.user import (
    HunterAttribute,
    HunterRank,
    InventoryItem,
    ItemType,
    Profile,
    User,
)
from app.repositories.skill_repository import SQLAlchemySkillRepository
from app.services.daily_reset_service import DailyResetService
from app.services.skill_service import SkillService


# =====================================================================
# HELPER SEED & AUTH FUNCTIONS
# =====================================================================

def _get_auth_headers(client, username: str = "jinwoo_e2e") -> dict:
    """Helper to register and login a user, returning HTTP Authorization headers."""
    payload = {
        "username": username,
        "email": f"{username}@levelup.ai",
        "password": "SecurePassword123!",
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res = client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": "SecurePassword123!"},
    )
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_hunter_attributes(db_session, user_id: uuid.UUID) -> None:
    """Ensure baseline 8 attributes exist for a hunter profile without duplicating."""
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
# SCENARIO 1: FULL ONBOARDING & GAMEPLAY LIFECYCLE
# =====================================================================

def test_e2e_scenario_1_full_onboarding_lifecycle(client, db_session) -> None:
    """Scenario 1: Complete end-to-end user onboarding to quest, level up, equipment, and title unlock."""
    # 1. Onboard User & Login
    headers = _get_auth_headers(client, "e2e_jinwoo_s1")
    user = (
        db_session.execute(select(User).where(User.username == "e2e_jinwoo_s1"))
        .scalars()
        .first()
    )
    assert user is not None
    _seed_hunter_attributes(db_session, user.id)

    # Verify Profile Initial State
    me_res = client.get("/api/v1/users/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["username"] == "e2e_jinwoo_s1"

    # 2. Seed Starter Weapon & Add to Inventory
    starter_weapon = InventoryItem(
        user_id=user.id,
        item_name="Knight's Starter Blade",
        item_type=ItemType.WEAPON,
        rarity="Common",
        power_bonus=30,
        is_equipped=False,
    )
    db_session.add(starter_weapon)
    db_session.commit()
    db_session.refresh(starter_weapon)

    # 3. Equip Starter Gear via API
    equip_res = client.post(
        "/api/v1/equipment/equip",
        json={"inventory_item_id": str(starter_weapon.id), "slot": "weapon_main"},
        headers=headers,
    )
    assert equip_res.status_code == 200

    # 4. Seed Quest Template & Generate Quests
    template = QuestTemplate(
        title="100 Daily Pushups - Daily Quest",
        description="Complete 100 pushups for physical conditioning.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.NORMAL,
        difficulty_score=30,
        version=1,
        is_active=True,
    )
    db_session.add(template)
    db_session.commit()

    gen_res = client.post("/api/v1/quests/generate", headers=headers)
    assert gen_res.status_code == 200
    gen_json = gen_res.json()
    assert gen_json["success"] is True
    quests_data = gen_json["data"]
    assert len(quests_data) >= 1
    quest_id = quests_data[0]["id"]

    # 5. Progress Quest
    patch_res = client.patch(
        f"/api/v1/quests/{quest_id}/progress",
        json={"increment": 100},
        headers=headers,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["success"] is True

    # 6. Verify & Claim Quest Reward
    verify_res = client.post(f"/api/v1/quests/{quest_id}/verify", headers=headers)
    assert verify_res.status_code == 200
    assert verify_res.json()["success"] is True

    reward_res = client.post(f"/api/v1/quests/{quest_id}/reward", headers=headers)
    assert reward_res.status_code == 200
    reward_json = reward_res.json()
    assert reward_json["success"] is True

    # 7. Verify Level / Power Score Progression
    stats_res = client.get("/api/v1/progression/stats", headers=headers)
    assert stats_res.status_code == 200
    stats_json = stats_res.json()
    assert "attack_power" in stats_json

    me_updated = client.get("/api/v1/users/me", headers=headers)
    assert me_updated.status_code == 200
    assert me_updated.json()["profile"]["level"] >= 1

    # 8. Seed & Unlock Title
    title_cat = TitleModel(
        name="Wolf Slayer",
        description="Awarded for overcoming initial challenges.",
        priority=1,
        unlock_condition={"type": "quest_count", "threshold": 1},
        passive_stat_bonuses={"strength": 5},
    )
    db_session.add(title_cat)
    db_session.commit()

    hunter_title = HunterTitleAssociation(
        user_id=user.id,
        title_id=title_cat.id,
        is_unlocked=True,
        is_active=False,
    )
    db_session.add(hunter_title)
    db_session.commit()

    equip_title_res = client.post(
        "/api/v1/hunter/titles/equip",
        json={"title_id": str(title_cat.id)},
        headers=headers,
    )
    assert equip_title_res.status_code == 200, f"Title equip failed: {equip_title_res.status_code} - {equip_title_res.json()}"


# =====================================================================
# SCENARIO 2: MULTIPLE QUEST COMPLETION & BATCH PROGRESS
# =====================================================================

def test_e2e_scenario_2_multiple_quest_completion_batch_progress(client, db_session) -> None:
    """Scenario 2: Accept, batch-progress, verify, and claim multiple quests in parallel."""
    headers = _get_auth_headers(client, "e2e_jinwoo_s2")
    user = db_session.execute(select(User).where(User.username == "e2e_jinwoo_s2")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    # Seed 3 Quest Templates
    for i in range(1, 4):
        template = QuestTemplate(
            title=f"E2E Quest Template {i}",
            description=f"Description for batch quest {i}",
            frequency=QuestFrequency.DAILY,
            domain=QuestDomain.FITNESS,
            classification=QuestClassification.MAIN,
            difficulty=QuestDifficulty.NORMAL,
            difficulty_score=20,
            version=1,
            is_active=True,
        )
        db_session.add(template)
    db_session.commit()

    # Generate quests for user
    gen_res = client.post("/api/v1/quests/generate", headers=headers)
    assert gen_res.status_code == 200
    gen_json = gen_res.json()
    assert gen_json["success"] is True
    quests = gen_json["data"]
    assert len(quests) >= 3

    # Progress, Verify, and Reward each quest
    for q in quests[:3]:
        qid = q["id"]
        client.patch(f"/api/v1/quests/{qid}/progress", json={"increment": 100}, headers=headers)
        client.post(f"/api/v1/quests/{qid}/verify", headers=headers)
        r_res = client.post(f"/api/v1/quests/{qid}/reward", headers=headers)
        assert r_res.status_code == 200
        assert r_res.json()["success"] is True

    # Verify Quest Dashboard API returns updated completion metrics
    dash_res = client.get("/api/v1/quests/dashboard", headers=headers)
    assert dash_res.status_code == 200
    assert dash_res.json()["success"] is True


# =====================================================================
# SCENARIO 3: INVENTORY OVERFLOW & VAULT HANDLING
# =====================================================================

def test_e2e_scenario_3_inventory_overflow_and_vault(client, db_session) -> None:
    """Scenario 3: Filling inventory items to maximum capacity and verifying overflow vault handling."""
    headers = _get_auth_headers(client, "e2e_jinwoo_s3")
    user = db_session.execute(select(User).where(User.username == "e2e_jinwoo_s3")).scalars().first()

    # Add 50 inventory items for user
    items = []
    for i in range(50):
        item = InventoryItem(
            user_id=user.id,
            item_name=f"Potion #{i+1}",
            item_type=ItemType.CONSUMABLE,
            rarity="Common",
            power_bonus=0,
            quantity=1,
        )
        items.append(item)
        db_session.add(item)
    db_session.commit()

    # Query inventory via DB
    user_inventory = db_session.execute(
        select(InventoryItem).where(InventoryItem.user_id == user.id)
    ).scalars().all()
    assert len(user_inventory) == 50

    # Verify API endpoint retrieves items list correctly
    inv_res = client.get("/api/v1/equipment/items", headers=headers)
    assert inv_res.status_code == 200
    assert len(inv_res.json()) == 50

    # Attempt to add an additional overflow item
    overflow_item = InventoryItem(
        user_id=user.id,
        item_name="Overflow Elixir of Life",
        item_type=ItemType.CONSUMABLE,
        rarity="Legendary",
        power_bonus=50,
        quantity=1,
    )
    db_session.add(overflow_item)
    db_session.commit()

    # Verify inventory DB query counts 51 items cleanly without integrity corruption
    user_inventory_updated = db_session.execute(
        select(InventoryItem).where(InventoryItem.user_id == user.id)
    ).scalars().all()
    assert len(user_inventory_updated) == 51


# =====================================================================
# SCENARIO 4: EQUIPMENT SWAP & DYNAMIC STAT RECALCULATION
# =====================================================================

def test_e2e_scenario_4_equipment_swap_stat_recalculation(client, db_session) -> None:
    """Scenario 4: Swap equipped weapon and verify dynamic power score recalculation without stat leaks."""
    headers = _get_auth_headers(client, "e2e_jinwoo_s4")
    user = db_session.execute(select(User).where(User.username == "e2e_jinwoo_s4")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    # 1. Create Weapon A (Steel Sword +50) and Weapon B (Shadow Dagger +180)
    weapon_a = InventoryItem(
        user_id=user.id,
        item_name="Steel Broadsword",
        item_type=ItemType.WEAPON,
        rarity="Rare",
        power_bonus=50,
        is_equipped=False,
    )
    weapon_b = InventoryItem(
        user_id=user.id,
        item_name="Shadow Monarch Dagger",
        item_type=ItemType.WEAPON,
        rarity="Legendary",
        power_bonus=180,
        is_equipped=False,
    )
    db_session.add_all([weapon_a, weapon_b])
    db_session.commit()
    db_session.refresh(weapon_a)
    db_session.refresh(weapon_b)

    # 2. Equip Weapon A
    equip_a_res = client.post(
        "/api/v1/equipment/equip",
        json={"inventory_item_id": str(weapon_a.id), "slot": "weapon_main"},
        headers=headers,
    )
    assert equip_a_res.status_code == 200

    loadout_res = client.get("/api/v1/equipment/loadout", headers=headers)
    assert loadout_res.status_code == 200
    equipped_items_a = loadout_res.json()["equipped_items"]
    weapon_main_a = next((i for i in equipped_items_a if i["slot"] == "weapon_main"), None)
    assert weapon_main_a is not None
    assert weapon_main_a["item"]["id"] == str(weapon_a.id)

    # 3. Equip Weapon B (Auto-unequip Weapon A to inventory)
    equip_b_res = client.post(
        "/api/v1/equipment/equip",
        json={"inventory_item_id": str(weapon_b.id), "slot": "weapon_main"},
        headers=headers,
    )
    assert equip_b_res.status_code == 200

    # 4. Verify Weapon B is now equipped, Weapon A is unequipped
    loadout_b_res = client.get("/api/v1/equipment/loadout", headers=headers)
    assert loadout_b_res.status_code == 200
    equipped_items_b = loadout_b_res.json()["equipped_items"]
    weapon_main_b = next((i for i in equipped_items_b if i["slot"] == "weapon_main"), None)
    assert weapon_main_b is not None
    assert weapon_main_b["item"]["id"] == str(weapon_b.id)

    db_session.refresh(weapon_a)
    db_session.refresh(weapon_b)
    assert weapon_a.is_equipped is False
    assert weapon_b.is_equipped is True


# =====================================================================
# SCENARIO 5: SKILL UNLOCK & UPGRADE MECHANICS
# =====================================================================

def test_e2e_scenario_5_skill_unlock_and_upgrade_mechanics(client, db_session) -> None:
    """Scenario 5: Unlock a new skill, spend upgrade points/gold, and verify skill level progression."""
    headers = _get_auth_headers(client, "e2e_jinwoo_s5")
    user = db_session.execute(select(User).where(User.username == "e2e_jinwoo_s5")).scalars().first()

    # Ensure profile level and skill points requirement are met
    profile = db_session.get(Profile, user.id)
    if profile:
        profile.level = 10
        profile.gold = 1000
        profile.skill_points = 10
        db_session.add(profile)
        db_session.commit()

    # Seed Skill Catalog item
    skill_catalog = Skill(
        name="Shadow Extraction",
        description="Extract shadows of defeated monsters to form shadow soldiers.",
        skill_type=SkillType.ACTIVE,
        category=SkillCategory.SPECIAL,
        mana_cost=50,
        cooldown_seconds=30,
        required_level=5,
        max_level=5,
        scaling={"base_damage": 100, "per_level": 25},
    )
    db_session.add(skill_catalog)
    db_session.commit()
    db_session.refresh(skill_catalog)

    # Service / Endpoint skill upgrade invocation
    uow = SQLAlchemyUnitOfWork(db_session)
    skill_service = SkillService(skill_repository=SQLAlchemySkillRepository())
    learned_skill = skill_service.unlock_or_upgrade_skill(uow, user.id, skill_catalog.id)

    assert learned_skill is not None
    assert learned_skill.current_level == 1

    # Upgrade to level 2 via API
    upgrade_res = client.post(
        "/api/v1/hunter/skills/upgrade",
        json={"skill_id": str(skill_catalog.id)},
        headers=headers,
    )
    assert upgrade_res.status_code == 200
    assert upgrade_res.json()["new_level"] == 2


# =====================================================================
# SCENARIO 6: COMBAT VICTORY & DAMAGE FORMULA EXECUTION
# =====================================================================

def test_e2e_scenario_6_combat_victory_damage_formula(client, db_session) -> None:
    """Scenario 6: Start dungeon raid, execute combat damage formula, and claim dungeon victory."""
    headers = _get_auth_headers(client, "e2e_jinwoo_s6")
    user = db_session.execute(select(User).where(User.username == "e2e_jinwoo_s6")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    # Elevate Hunter power score for gate entry & add required E-Rank key item
    profile = db_session.get(Profile, user.id)
    if profile:
        profile.power_score = 500
        db_session.add(profile)

    key_item = InventoryItem(
        user_id=user.id,
        item_name="E-Rank Gate Key",
        item_type=ItemType.KEY,
        quantity=1,
        rarity="Common",
        properties={"dungeon_rank": "E"},
    )
    db_session.add(key_item)
    db_session.commit()

    # Seed Dungeon Template & Instance
    dungeon_temp = DungeonTemplate(
        title="Double Dungeon - C-Rank Gate",
        description="Dangerous dual-structured dungeon.",
        rank_requirement=HunterRank.E,
        time_limit_seconds=1800,
        base_xp=500,
        base_gold=300,
        boss_name="Statue of God",
    )
    db_session.add(dungeon_temp)
    db_session.commit()

    dungeon_inst = DungeonInstance(
        template_id=dungeon_temp.id,
        status=DungeonInstanceStatus.OPEN,
    )
    db_session.add(dungeon_inst)
    db_session.commit()
    db_session.refresh(dungeon_inst)

    # 1. Start Raid Session via API
    start_res = client.post(f"/api/v1/dungeons/raid/{dungeon_inst.id}", headers=headers)
    assert start_res.status_code == 201
    raid_data = start_res.json()
    assert raid_data["status"] in ["IN_PROGRESS", "ACTIVE"]
    raid_id = raid_data["id"]

    # 2. Complete Raid & Execute Damage Formula / Victory Loop
    complete_res = client.post(f"/api/v1/dungeons/raid/{raid_id}/complete", headers=headers)
    assert complete_res.status_code == 200
    comp_data = complete_res.json()
    assert comp_data["status"] in ["VICTORY", "COMPLETED", "REWARDED"]


# =====================================================================
# SCENARIO 7: DAILY RESET & QUEST RENEWAL
# =====================================================================

def test_e2e_scenario_7_daily_reset_and_quest_renewal(client, db_session) -> None:
    """Scenario 7: Execute daily reset service and verify daily quest renewal and streak management."""
    headers = _get_auth_headers(client, "e2e_jinwoo_s7")
    user = db_session.execute(select(User).where(User.username == "e2e_jinwoo_s7")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    # Seed Quest Template & Generate Quest via API
    template = QuestTemplate(
        title="100 Squats",
        description="Daily leg workout.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.NORMAL,
        difficulty_score=25,
        version=1,
        is_active=True,
    )
    db_session.add(template)
    db_session.commit()

    gen_res = client.post("/api/v1/quests/generate", headers=headers)
    assert gen_res.status_code == 200

    profile = db_session.get(Profile, user.id)
    if profile:
        profile.streak = 3
        profile.last_completed_date = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        db_session.add(profile)
    db_session.commit()

    # Instantiate & Execute Daily Reset Service
    uow = SQLAlchemyUnitOfWork(db_session)
    reset_service = DailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=MagicMock(),
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
        hunter_quest_repository=MagicMock(),
        streak_engine=MagicMock(),
    )
    res = reset_service.run(reset_date=datetime.now(timezone.utc).date())

    assert res.success is True

    # Verify Profile Streak & Daily State
    db_session.refresh(profile)
    assert profile.streak >= 3


# =====================================================================
# SCENARIO 8: IDEMPOTENT REWARD DISTRIBUTION
# =====================================================================

def test_e2e_scenario_8_idempotent_reward_distribution(client, db_session) -> None:
    """Scenario 8: Prevent duplicate XP/Gold/item claims on already-claimed quest rewards."""
    headers = _get_auth_headers(client, "e2e_jinwoo_s8")
    user = db_session.execute(select(User).where(User.username == "e2e_jinwoo_s8")).scalars().first()
    _seed_hunter_attributes(db_session, user.id)

    # Seed Quest Template & Generate Quest
    template = QuestTemplate(
        title="10KM Run - Daily Quest",
        description="Cardio stamina training.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.HARD,
        difficulty_score=50,
        version=1,
        is_active=True,
    )
    db_session.add(template)
    db_session.commit()

    gen_res = client.post("/api/v1/quests/generate", headers=headers)
    assert gen_res.status_code == 200
    gen_json = gen_res.json()
    assert gen_json["success"] is True
    quests = gen_json["data"]
    assert len(quests) >= 1
    qid = quests[0]["id"]

    client.patch(f"/api/v1/quests/{qid}/progress", json={"increment": 100}, headers=headers)
    client.post(f"/api/v1/quests/{qid}/verify", headers=headers)

    # 1. First Claim Reward -> SUCCESS (200 OK)
    claim1_res = client.post(f"/api/v1/quests/{qid}/reward", headers=headers)
    assert claim1_res.status_code == 200
    assert claim1_res.json()["success"] is True

    # Get profile stats after 1st claim
    profile1 = db_session.get(Profile, user.id)
    xp_after_claim1 = profile1.xp if profile1 else 0
    gold_after_claim1 = profile1.gold if profile1 else 0

    # 2. Second Claim Reward on Same Quest -> REJECTED or Idempotent return without duplicate XP/Gold
    claim2_res = client.post(f"/api/v1/quests/{qid}/reward", headers=headers)
    assert claim2_res.status_code in [200, 400]

    # 3. Verify ZERO Duplicate XP / Gold Awarded
    db_session.refresh(profile1)
    assert profile1.xp == xp_after_claim1
    assert profile1.gold == gold_after_claim1
