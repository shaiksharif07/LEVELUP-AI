"""Comprehensive API integration tests for Sprint 6 Module 6: REST API & DTO Schemas."""

import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, get_password_hash
from app.models.equipment import (
    EquipmentSlot,
    ItemTemplate,
    LootDropRule,
    LootTable,
    Rarity,
)
from app.models.inventory import InventoryContainer
from app.models.item import ContainerType, ContainerVisibility, ItemCategory
from app.models.user import (
    HunterAttribute,
    HunterRank,
    InventoryItem,
    ItemType,
    Profile,
    User,
    UserRole,
)


def _create_hunter(
    db_session: Session,
    username_prefix: str = "hunter",
    level: int = 10,
    power_score: int = 1500,
    streak: int = 5,
    strength: int = 20,
    role: UserRole = UserRole.PLAYER,
) -> tuple[User, dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"{username_prefix}_{suffix}",
        email=f"{username_prefix}_{suffix}@levelup.ai",
        hashed_password=get_password_hash("StrongPass123!"),
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(
        user_id=user.id,
        level=level,
        power_score=power_score,  # 1500 -> Rank D
        streak=streak,
    )
    db_session.add(profile)

    attr = HunterAttribute(
        profile_id=user.id,
        name="strength",
        current_value=strength,
    )
    db_session.add(attr)
    db_session.commit()
    db_session.refresh(user)

    token = create_access_token(subject=str(user.id), role=user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def hunter_a(db_session: Session):
    return _create_hunter(db_session, username_prefix="hunter_a", level=15, power_score=1500, streak=10, strength=25)


@pytest.fixture
def hunter_b(db_session: Session):
    return _create_hunter(db_session, username_prefix="hunter_b", level=1, power_score=100, streak=0, strength=5)


@pytest.fixture
def admin_hunter(db_session: Session):
    return _create_hunter(
        db_session,
        username_prefix="admin",
        level=50,
        power_score=5000,
        streak=10,
        strength=50,
        role=UserRole.ADMIN,
    )


@pytest.fixture
def catalog_templates(db_session: Session) -> list[ItemTemplate]:
    t1 = ItemTemplate(
        name="Knight Killer Dagger",
        description="High speed dagger",
        category=ItemCategory.WEAPON,
        item_type=ItemType.WEAPON,
        rarity=Rarity.RARE,
        slot=EquipmentSlot.WEAPON_MAIN,
        rank_requirement=HunterRank.D,
        level_requirement=5,
        base_power_bonus=120,
        weight=1.5,
        max_durability=100,
        stat_modifiers={"agility": 12},
    )
    t2 = ItemTemplate(
        name="Elixir of Vitality",
        description="Restores HP",
        category=ItemCategory.CONSUMABLE,
        item_type=ItemType.CONSUMABLE,
        rarity=Rarity.COMMON,
        slot=None,
        rank_requirement=HunterRank.E,
        level_requirement=1,
        base_power_bonus=0,
        weight=0.3,
        max_durability=100,
        max_stack=99,
    )
    t3 = ItemTemplate(
        name="Monarch Greatblade",
        description="Mythic blade",
        category=ItemCategory.WEAPON,
        item_type=ItemType.WEAPON,
        rarity=Rarity.MYTHIC,
        slot=EquipmentSlot.WEAPON_MAIN,
        rank_requirement=HunterRank.S,
        level_requirement=80,
        base_power_bonus=999,
        weight=5.0,
        max_durability=200,
    )
    db_session.add_all([t1, t2, t3])
    db_session.commit()
    for t in (t1, t2, t3):
        db_session.refresh(t)
    return [t1, t2, t3]


@pytest.fixture
def loot_table_setup(db_session: Session, catalog_templates: list[ItemTemplate]) -> tuple[LootTable, LootTable]:
    table_d = LootTable(name="D-Rank Gate Loot", rank_requirement=HunterRank.D)
    table_s = LootTable(name="S-Rank Monarch Loot", rank_requirement=HunterRank.S)
    db_session.add_all([table_d, table_s])
    db_session.flush()

    db_session.add(
        LootDropRule(
            loot_table_id=table_d.id,
            item_template_id=catalog_templates[0].id,
            drop_chance=1.0,
            min_quantity=1,
            max_quantity=1,
        )
    )
    db_session.add(
        LootDropRule(
            loot_table_id=table_s.id,
            item_template_id=catalog_templates[2].id,
            drop_chance=1.0,
            min_quantity=1,
            max_quantity=1,
        )
    )
    db_session.commit()
    db_session.refresh(table_d)
    db_session.refresh(table_s)
    return table_d, table_s


# =============================================================================
# A. Item Catalog Tests
# =============================================================================


def test_item_catalog_list_filter_paginate_and_missing(
    client: TestClient, hunter_a, catalog_templates: list[ItemTemplate]
):
    _, headers = hunter_a

    # List paginated
    resp = client.get("/api/v1/items?page=1&page_size=2", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["error"] is None
    assert body["request_id"]
    assert len(body["data"]["items"]) == 2
    assert body["data"]["pagination"]["total"] == 3
    assert body["data"]["pagination"]["total_pages"] == 2

    # Filter by search + category endpoint
    cat_resp = client.get("/api/v1/items/category/weapon", headers=headers)
    assert cat_resp.status_code == 200
    assert cat_resp.json()["data"]["pagination"]["total"] == 2

    # Filter by rarity endpoint
    rar_resp = client.get("/api/v1/items/rarity/Mythic", headers=headers)
    assert rar_resp.status_code == 200
    assert len(rar_resp.json()["data"]["items"]) == 1
    assert rar_resp.json()["data"]["items"][0]["name"] == "Monarch Greatblade"

    # Search query
    search_resp = client.get("/api/v1/items?search=Vitality", headers=headers)
    assert search_resp.status_code == 200
    assert len(search_resp.json()["data"]["items"]) == 1

    # Get by ID
    tid = str(catalog_templates[0].id)
    detail_resp = client.get(f"/api/v1/items/{tid}", headers=headers)
    assert detail_resp.status_code == 200
    assert detail_resp.json()["data"]["id"] == tid

    # Missing item -> 404
    missing_resp = client.get(f"/api/v1/items/{uuid.uuid4()}", headers=headers)
    assert missing_resp.status_code == 404
    assert missing_resp.json()["success"] is False
    assert missing_resp.json()["error"]["code"] == "ITEM_TEMPLATE_NOT_FOUND"


# =============================================================================
# B. Inventory Tests
# =============================================================================


def test_inventory_full_lifecycle(client: TestClient, db_session: Session, hunter_a, admin_hunter):
    user, headers = hunter_a
    _, admin_headers = admin_hunter

    # Ordinary player cannot mint arbitrary items directly (DEF-03)
    forbidden_add = client.post(
        "/api/v1/inventory/items",
        json={
            "item_name": "Exploit Sword",
            "item_type": "weapon",
            "category": "weapon",
            "quantity": 1,
            "power_bonus": 99999,
        },
        headers=headers,
    )
    assert forbidden_add.status_code == 403

    # Admin minting endpoint works for ADMIN role
    admin_add = client.post(
        "/api/v1/inventory/items",
        json={
            "item_name": "Admin Grant Token",
            "item_type": "quest_item",
            "category": "quest_item",
            "quantity": 1,
        },
        headers=admin_headers,
    )
    assert admin_add.status_code == 201

    # Seed stackable item for player lifecycle test
    seeded_item = InventoryItem(
        user_id=user.id,
        item_name="Shadow Crystal",
        item_type=ItemType.CONSUMABLE,
        category=ItemCategory.MATERIAL,
        quantity=10,
        rarity="Rare",
        weight=0.5,
        is_stackable=True,
        max_stack_size=99,
    )
    db_session.add(seeded_item)
    db_session.commit()
    db_session.refresh(seeded_item)
    item_id = str(seeded_item.id)
    assert seeded_item.quantity == 10
    assert seeded_item.is_stackable is True

    # 2. Retrieve inventory & single item
    list_resp = client.get("/api/v1/inventory?rarity=Rare", headers=headers)
    assert list_resp.status_code == 200
    assert list_resp.json()["data"]["pagination"]["total"] == 1

    single_resp = client.get(f"/api/v1/inventory/{item_id}", headers=headers)
    assert single_resp.status_code == 200
    assert single_resp.json()["data"]["item_name"] == "Shadow Crystal"

    # 3. Search inventory
    search_resp = client.get("/api/v1/inventory/search?q=Shadow", headers=headers)
    assert search_resp.status_code == 200
    assert len(search_resp.json()["data"]["items"]) == 1

    # 4. Favorite & Lock toggles
    fav_resp = client.post(f"/api/v1/inventory/items/{item_id}/favorite", headers=headers)
    assert fav_resp.status_code == 200
    assert fav_resp.json()["data"]["value"] is True

    lock_resp = client.post(f"/api/v1/inventory/items/{item_id}/lock", headers=headers)
    assert lock_resp.status_code == 200
    assert lock_resp.json()["data"]["value"] is True

    # Locked item cannot be deleted or split -> 409
    locked_del = client.delete(f"/api/v1/inventory/items/{item_id}?quantity=1", headers=headers)
    assert locked_del.status_code == 409
    locked_split = client.post(
        f"/api/v1/inventory/items/{item_id}/split",
        json={"split_quantity": 2},
        headers=headers,
    )
    assert locked_split.status_code == 409

    # Unlock item
    client.post(f"/api/v1/inventory/items/{item_id}/lock", headers=headers)

    # 5. Split stack (preserves is_stackable!)
    split_resp = client.post(
        f"/api/v1/inventory/items/{item_id}/split",
        json={"split_quantity": 4},
        headers=headers,
    )
    assert split_resp.status_code == 201
    new_stack_id = split_resp.json()["data"]["new_stack"]["id"]
    assert split_resp.json()["data"]["source_item"]["quantity"] == 6
    assert split_resp.json()["data"]["new_stack"]["quantity"] == 4
    assert split_resp.json()["data"]["new_stack"]["is_stackable"] is True

    # 6. Merge stacks back together
    merge_resp = client.post(
        "/api/v1/inventory/items/merge",
        json={"source_item_id": new_stack_id, "target_item_id": item_id},
        headers=headers,
    )
    assert merge_resp.status_code == 200
    assert merge_resp.json()["data"]["quantity"] == 10

    # 7. Self-merge rejected -> 422
    self_merge = client.post(
        "/api/v1/inventory/items/merge",
        json={"source_item_id": item_id, "target_item_id": item_id},
        headers=headers,
    )
    assert self_merge.status_code == 422

    # 8. Capacity & weight summaries
    cap_resp = client.get("/api/v1/inventory/capacity", headers=headers)
    assert cap_resp.status_code == 200
    assert cap_resp.json()["data"]["used_slots"] == 1
    assert cap_resp.json()["data"]["is_full"] is False

    wt_resp = client.get("/api/v1/inventory/weight", headers=headers)
    assert wt_resp.status_code == 200
    assert wt_resp.json()["data"]["total_weight"] == 5.0  # 10 * 0.5kg

    # 9. Partial delete & full delete
    del_part = client.delete(f"/api/v1/inventory/items/{item_id}?quantity=3", headers=headers)
    assert del_part.status_code == 200
    assert del_part.json()["data"]["deleted"] is False
    assert del_part.json()["data"]["remaining_quantity"] == 7

    del_all = client.delete(f"/api/v1/inventory/items/{item_id}", headers=headers)
    assert del_all.status_code == 200
    assert del_all.json()["data"]["deleted"] is True
    assert del_all.json()["data"]["remaining_quantity"] == 0

    # Confirm deleted -> 404
    gone_resp = client.get(f"/api/v1/inventory/{item_id}", headers=headers)
    assert gone_resp.status_code == 404

    # 10. Repair durability validation (requires real Profile.gold via EconomyService)
    from app.models.user import Profile

    profile = db_session.get(Profile, user.id)
    assert profile is not None
    profile.gold = 200
    damaged = InventoryItem(
        user_id=user.id,
        item_name="Damaged Blade",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        current_durability=80,
        max_durability=100,
    )
    db_session.add(damaged)
    db_session.commit()

    # Insufficient gold (20 * 5 = 100 required)
    poor_repair = client.post(
        f"/api/v1/inventory/items/{damaged.id}/repair",
        json={"cost_paid": 10},
        headers=headers,
    )
    assert poor_repair.status_code == 422

    # Valid repair debits exactly 100 gold via EconomyService
    ok_repair = client.post(
        f"/api/v1/inventory/items/{damaged.id}/repair",
        json={"cost_paid": 100},
        headers=headers,
    )
    assert ok_repair.status_code == 200
    assert ok_repair.json()["data"]["repaired_points"] == 20
    assert ok_repair.json()["data"]["item"]["current_durability"] == 100
    db_session.expire_all()
    assert db_session.get(Profile, user.id).gold == 100  # type: ignore[union-attr]

    # Already full durability -> 409
    full_repair = client.post(
        f"/api/v1/inventory/items/{damaged.id}/repair",
        json={"cost_paid": 100},
        headers=headers,
    )
    assert full_repair.status_code == 409


# =============================================================================
# C. Containers Tests & Policies
# =============================================================================


def test_containers_crud_move_limits_and_idor(client: TestClient, db_session: Session, hunter_a, hunter_b):
    _, headers_a = hunter_a
    _, headers_b = hunter_b

    # Create container with tight capacity & weight
    create_resp = client.post(
        "/api/v1/inventory/containers",
        json={
            "name": "Personal Vault",
            "container_type": "vault",
            "visibility": "private",
            "slot_capacity": 1,
            "weight_capacity": 10.0,
        },
        headers=headers_a,
    )
    assert create_resp.status_code == 201
    vault_id = create_resp.json()["data"]["id"]

    # List & get container
    list_resp = client.get("/api/v1/inventory/containers", headers=headers_a)
    assert list_resp.status_code == 200
    assert len(list_resp.json()["data"]) == 1

    get_resp = client.get(f"/api/v1/inventory/containers/{vault_id}", headers=headers_a)
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["name"] == "Personal Vault"

    # IDOR: Hunter B cannot access Hunter A's private container
    b_get = client.get(f"/api/v1/inventory/containers/{vault_id}", headers=headers_b)
    assert b_get.status_code == 403
    b_items = client.get(f"/api/v1/inventory/containers/{vault_id}/items", headers=headers_b)
    assert b_items.status_code == 403

    # Seed items for container transfer & policy tests (player cannot mint directly)
    item1_obj = InventoryItem(
        user_id=hunter_a[0].id,
        item_name="Iron Ore",
        item_type=ItemType.QUEST_ITEM,
        category=ItemCategory.MATERIAL,
        quantity=1,
        weight=5.0,
    )
    item2_obj = InventoryItem(
        user_id=hunter_a[0].id,
        item_name="Gold Bar",
        item_type=ItemType.QUEST_ITEM,
        category=ItemCategory.MATERIAL,
        quantity=1,
        weight=2.0,
    )
    db_session.add_all([item1_obj, item2_obj])
    db_session.commit()
    item1 = {"id": str(item1_obj.id)}
    item2 = {"id": str(item2_obj.id)}

    move_resp = client.post(
        f"/api/v1/inventory/containers/{vault_id}/move",
        json={"item_id": item1["id"]},
        headers=headers_a,
    )
    assert move_resp.status_code == 200
    assert move_resp.json()["data"]["target_container_id"] == vault_id

    # Verify container items
    c_items = client.get(f"/api/v1/inventory/containers/{vault_id}/items", headers=headers_a)
    assert c_items.status_code == 200
    assert len(c_items.json()["data"]["items"]) == 1
    assert c_items.json()["data"]["container"]["current_weight"] == 5.0

    # Slot capacity enforced (slot_capacity=1)
    full_resp = client.post(
        f"/api/v1/inventory/containers/{vault_id}/move",
        json={"item_id": item2["id"]},
        headers=headers_a,
    )
    assert full_resp.status_code == 409

    # Weight capacity enforced on move to container
    heavy_container = InventoryContainer(
        owner_id=hunter_a[0].id,
        name="Tiny Pouch",
        container_type=ContainerType.VAULT,
        visibility=ContainerVisibility.PRIVATE,
        slot_capacity=10,
        item_capacity=10,
        weight_capacity=2.0,
        max_weight=2.0,
    )
    boulder_obj = InventoryItem(
        user_id=hunter_a[0].id,
        item_name="Boulder",
        item_type=ItemType.QUEST_ITEM,
        category=ItemCategory.MATERIAL,
        quantity=1,
        weight=50.0,
    )
    db_session.add_all([heavy_container, boulder_obj])
    db_session.commit()

    overweight_move = client.post(
        f"/api/v1/inventory/containers/{heavy_container.id}/move",
        json={"item_id": str(boulder_obj.id)},
        headers=headers_a,
    )
    assert overweight_move.status_code == 409

    # IDOR: Hunter B cannot mint into Hunter A's container (403)
    idor_add = client.post(
        "/api/v1/inventory/items",
        json={
            "item_name": "Contraband",
            "item_type": "quest_item",
            "category": "material",
            "quantity": 1,
            "container_id": vault_id,
        },
        headers=headers_b,
    )
    assert idor_add.status_code == 403

    # IDOR: Hunter B cannot move Hunter A's item
    idor_move = client.post(
        f"/api/v1/inventory/containers/{vault_id}/move",
        json={"item_id": item2["id"]},
        headers=headers_b,
    )
    assert idor_move.status_code == 403


# =============================================================================
# D. Equipment Loadouts, Swaps, Stats & Restrictions
# =============================================================================


def test_equipment_loadouts_swap_stats_and_restrictions(
    client: TestClient, db_session: Session, hunter_a, hunter_b
):
    user_a, headers_a = hunter_a
    user_b, headers_b = hunter_b

    # Create two named loadouts
    ld1_resp = client.post(
        "/api/v1/equipment/loadouts",
        json={"name": "Boss Raid Build", "is_default": True},
        headers=headers_a,
    )
    assert ld1_resp.status_code == 201
    ld1_id = ld1_resp.json()["data"]["id"]

    ld2_resp = client.post(
        "/api/v1/equipment/loadouts",
        json={"name": "Speed Farm Build", "is_default": False},
        headers=headers_a,
    )
    assert ld2_resp.status_code == 201
    ld2_id = ld2_resp.json()["data"]["id"]

    # Update loadout to become default
    upd_resp = client.put(
        f"/api/v1/equipment/loadouts/{ld2_id}",
        json={"name": "Speed Clear v2", "is_default": True},
        headers=headers_a,
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["data"]["name"] == "Speed Clear v2"
    assert upd_resp.json()["data"]["is_default"] is True

    # List loadouts
    list_ld = client.get("/api/v1/equipment/loadouts", headers=headers_a)
    assert list_ld.status_code == 200
    assert len(list_ld.json()["data"]) == 2

    # Create weapons & restricted items
    sword1 = InventoryItem(
        user_id=user_a.id,
        item_name="Steel Longsword",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        power_bonus=100,
        current_durability=100,
        max_durability=100,
        properties={"rank_requirement": "E", "level_requirement": 1, "stat_modifiers": {"strength": 10}},
    )
    sword2 = InventoryItem(
        user_id=user_a.id,
        item_name="Broken Shadow Sword",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        power_bonus=200,
        current_durability=0,  # Broken -> 0 effective power
        max_durability=100,
        properties={"rank_requirement": "D", "level_requirement": 5, "stat_modifiers": {"strength": 25}},
    )
    high_rank_item = InventoryItem(
        user_id=user_a.id,
        item_name="Monarch Relic",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        power_bonus=500,
        properties={"rank_requirement": "S", "level_requirement": 50},
    )
    high_attr_item = InventoryItem(
        user_id=user_a.id,
        item_name="Titan Hammer",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        power_bonus=300,
        properties={"required_attributes": {"strength": 99}},
    )
    user_b_item = InventoryItem(
        user_id=user_b.id,
        item_name="Hunter B Dagger",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        power_bonus=50,
    )
    db_session.add_all([sword1, sword2, high_rank_item, high_attr_item, user_b_item])
    db_session.commit()

    # Equip sword1 into ld1
    eq_resp = client.post(
        "/api/v1/equipment/swap",
        json={"inventory_item_id": str(sword1.id), "slot": "weapon_main", "loadout_id": ld1_id},
        headers=headers_a,
    )
    assert eq_resp.status_code == 200
    assert eq_resp.json()["data"]["equipped_item"]["id"] == str(sword1.id)
    assert eq_resp.json()["data"]["unequipped_item"] is None
    assert eq_resp.json()["data"]["total_equipment_power"] == 100

    # Swap sword2 into same slot
    swap_resp = client.post(
        "/api/v1/equipment/swap",
        json={"inventory_item_id": str(sword2.id), "slot": "weapon_main", "loadout_id": ld1_id},
        headers=headers_a,
    )
    assert swap_resp.status_code == 200
    assert swap_resp.json()["data"]["equipped_item"]["id"] == str(sword2.id)
    assert swap_resp.json()["data"]["unequipped_item"]["id"] == str(sword1.id)

    # Check equipment overview & stats (sword2 is broken!)
    overview = client.get(f"/api/v1/equipment?loadout_id={ld1_id}", headers=headers_a)
    assert overview.status_code == 200
    assert overview.json()["data"]["total_equipment_power"] == 200

    stats = client.get(f"/api/v1/equipment/stats?loadout_id={ld1_id}", headers=headers_a)
    assert stats.status_code == 200
    assert stats.json()["data"]["total_equipment_power"] == 200
    assert stats.json()["data"]["effective_equipment_power"] == 0
    assert stats.json()["data"]["broken_items_count"] == 1

    # Invalid slot compatibility (weapon in helmet) -> 422
    bad_slot = client.post(
        "/api/v1/equipment/swap",
        json={"inventory_item_id": str(sword1.id), "slot": "helmet"},
        headers=headers_a,
    )
    assert bad_slot.status_code == 422

    # Rank/level restriction -> 403
    rank_denied = client.post(
        "/api/v1/equipment/swap",
        json={"inventory_item_id": str(high_rank_item.id), "slot": "weapon_main"},
        headers=headers_a,
    )
    assert rank_denied.status_code == 403
    assert rank_denied.json()["error"]["code"] == "INSUFFICIENT_RANK"

    # Required attribute restriction -> 403
    attr_denied = client.post(
        "/api/v1/equipment/swap",
        json={"inventory_item_id": str(high_attr_item.id), "slot": "weapon_main"},
        headers=headers_a,
    )
    assert attr_denied.status_code == 403
    assert attr_denied.json()["error"]["code"] == "INSUFFICIENT_ATTRIBUTE"

    # IDOR: cannot equip Hunter B's item or modify Hunter B's loadout
    idor_equip = client.post(
        "/api/v1/equipment/swap",
        json={"inventory_item_id": str(user_b_item.id), "slot": "weapon_main"},
        headers=headers_a,
    )
    assert idor_equip.status_code == 403

    idor_loadout = client.put(
        f"/api/v1/equipment/loadouts/{ld1_id}",
        json={"name": "Hacked Build"},
        headers=headers_b,
    )
    assert idor_loadout.status_code == 403


# =============================================================================
# E. Consumables Tests
# =============================================================================


def test_consumables_use_validation_and_idor(client: TestClient, db_session: Session, hunter_a, hunter_b):
    user_a, headers_a = hunter_a
    _, headers_b = hunter_b

    potion = InventoryItem(
        user_id=user_a.id,
        item_name="Strength Potion",
        item_type=ItemType.CONSUMABLE,
        category=ItemCategory.CONSUMABLE,
        quantity=3,
        properties={"effect_type": "stat_buff", "stat_name": "strength", "effect_amount": 5},
    )
    sword = InventoryItem(
        user_id=user_a.id,
        item_name="Not A Potion",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=1,
    )
    db_session.add_all([potion, sword])
    db_session.commit()

    # Valid consumption
    ok_resp = client.post(
        f"/api/v1/inventory/consumables/{potion.id}/use",
        json={"quantity": 2},
        headers=headers_a,
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["data"]["amount"] == 10
    assert ok_resp.json()["data"]["remaining_quantity"] == 1

    # Insufficient quantity -> 409
    too_many = client.post(
        f"/api/v1/inventory/consumables/{potion.id}/use",
        json={"quantity": 5},
        headers=headers_a,
    )
    assert too_many.status_code == 409

    # Non-consumable -> 422
    not_consumable = client.post(
        f"/api/v1/inventory/consumables/{sword.id}/use",
        json={"quantity": 1},
        headers=headers_a,
    )
    assert not_consumable.status_code == 422

    # IDOR: Hunter B cannot consume Hunter A's potion
    idor_use = client.post(
        f"/api/v1/inventory/consumables/{potion.id}/use",
        json={"quantity": 1},
        headers=headers_b,
    )
    assert idor_use.status_code == 403


# =============================================================================
# F. Loot Tests (Authoritative Roll, Idempotent Claim, History, Rollback)
# =============================================================================


def test_loot_roll_claim_idempotency_history_and_rollback(
    client: TestClient,
    db_session: Session,
    hunter_a,
    loot_table_setup: tuple[LootTable, LootTable],
):
    user_a, headers_a = hunter_a
    table_d, table_s = loot_table_setup

    # 1. Server-side roll preview (does not grant items)
    roll_resp = client.post(
        "/api/v1/loot/roll",
        json={"loot_table_id": str(table_d.id), "source": "dungeon_clear"},
        headers=headers_a,
    )
    assert roll_resp.status_code == 200
    assert len(roll_resp.json()["data"]["rolled_items"]) == 1
    assert roll_resp.json()["data"]["rolled_items"][0]["name"] == "Knight Killer Dagger"

    # Reject client-supplied reward tampering (extra="forbid")
    tamper_resp = client.post(
        "/api/v1/loot/roll",
        json={
            "loot_table_id": str(table_d.id),
            "source": "dungeon_clear",
            "rarity": "Mythic",
        },
        headers=headers_a,
    )
    assert tamper_resp.status_code == 422

    # Rank restriction enforced on S-rank loot table
    denied_s = client.post(
        "/api/v1/loot/claim",
        json={"loot_table_id": str(table_s.id), "idempotency_key": "claim-key-rank-s-001"},
        headers=headers_a,
    )
    assert denied_s.status_code == 403

    # Missing loot table -> 404
    missing_table = client.post(
        "/api/v1/loot/claim",
        json={"loot_table_id": str(uuid.uuid4()), "idempotency_key": "claim-key-missing-001"},
        headers=headers_a,
    )
    assert missing_table.status_code == 404

    # 2. Authorized atomic loot claim
    claim_resp = client.post(
        "/api/v1/loot/claim",
        json={
            "loot_table_id": str(table_d.id),
            "idempotency_key": "dungeon-clear-abc-123",
            "source": "dungeon_boss",
        },
        headers=headers_a,
    )
    assert claim_resp.status_code == 200
    assert len(claim_resp.json()["data"]["claimed_items"]) == 1
    assert len(claim_resp.json()["data"]["claimed_item_ids"]) == 1

    # 3. Duplicate claim prevented -> 409
    dup_resp = client.post(
        "/api/v1/loot/claim",
        json={
            "loot_table_id": str(table_d.id),
            "idempotency_key": "dungeon-clear-abc-123",
            "source": "dungeon_boss",
        },
        headers=headers_a,
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "LOOT_ALREADY_CLAIMED"

    # 4. Loot history returns granted item
    hist_resp = client.get("/api/v1/loot/history?page=1&page_size=10", headers=headers_a)
    assert hist_resp.status_code == 200
    assert hist_resp.json()["data"]["pagination"]["total"] == 1
    assert hist_resp.json()["data"]["items"][0]["item_name"] == "Knight Killer Dagger"

    # 5. Transaction rollback on failure mid-claim leaves no partial item
    before_count = db_session.query(InventoryItem).filter_by(user_id=user_a.id).count()
    with patch(
        "app.repositories.loot_repository.SQLAlchemyLootRepository.record_audit_event",
        side_effect=RuntimeError("simulated DB failure"),
    ):
        fail_resp = client.post(
            "/api/v1/loot/claim",
            json={
                "loot_table_id": str(table_d.id),
                "idempotency_key": "rollback-test-key-001",
                "source": "dungeon_boss",
            },
            headers=headers_a,
        )
    assert fail_resp.status_code == 500
    assert "simulated DB failure" not in fail_resp.text
    after_count = db_session.query(InventoryItem).filter_by(user_id=user_a.id).count()
    assert after_count == before_count


# =============================================================================
# G. Security & OpenAPI Verification Tests
# =============================================================================


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/items"),
        ("GET", "/api/v1/inventory"),
        ("GET", "/api/v1/inventory/capacity"),
        ("GET", "/api/v1/inventory/weight"),
        ("GET", "/api/v1/inventory/containers"),
        ("GET", "/api/v1/equipment"),
        ("GET", "/api/v1/equipment/loadouts"),
        ("GET", "/api/v1/equipment/stats"),
        ("GET", "/api/v1/loot/history"),
    ],
)
def test_unauthenticated_requests_rejected(client: TestClient, method: str, path: str):
    resp = client.request(method, path)
    assert resp.status_code == 401


def test_invalid_payloads_and_openapi_registration(client: TestClient, hunter_a, admin_hunter):
    _, headers = hunter_a
    _, admin_headers = admin_hunter

    # Negative quantity / unknown field (mass assignment) rejected (tested as ADMIN past RBAC)
    bad_add = client.post(
        "/api/v1/inventory/items",
        json={"item_name": "Bad", "item_type": "weapon", "quantity": -5},
        headers=admin_headers,
    )
    assert bad_add.status_code == 422

    mass_assign = client.post(
        "/api/v1/inventory/items",
        json={"item_name": "Hack", "item_type": "weapon", "quantity": 1, "user_id": str(uuid.uuid4())},
        headers=admin_headers,
    )
    assert mass_assign.status_code == 422

    # Invalid UUID path param -> 422
    bad_uuid = client.get("/api/v1/inventory/not-a-uuid", headers=headers)
    assert bad_uuid.status_code == 422

    # OpenAPI schema contains all Sprint 6 Module 6 paths and tags
    openapi_resp = client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    spec = openapi_resp.json()
    paths = spec["paths"]
    expected_paths = [
        "/api/v1/items",
        "/api/v1/items/{item_id}",
        "/api/v1/items/category/{category}",
        "/api/v1/items/rarity/{rarity}",
        "/api/v1/inventory",
        "/api/v1/inventory/{item_id}",
        "/api/v1/inventory/items",
        "/api/v1/inventory/items/{item_id}",
        "/api/v1/inventory/items/{item_id}/split",
        "/api/v1/inventory/items/merge",
        "/api/v1/inventory/items/{item_id}/repair",
        "/api/v1/inventory/capacity",
        "/api/v1/inventory/weight",
        "/api/v1/inventory/search",
        "/api/v1/inventory/containers",
        "/api/v1/inventory/containers/{container_id}",
        "/api/v1/inventory/containers/{container_id}/items",
        "/api/v1/inventory/containers/{container_id}/move",
        "/api/v1/inventory/consumables/{item_id}/use",
        "/api/v1/equipment",
        "/api/v1/equipment/loadout",
        "/api/v1/equipment/loadouts",
        "/api/v1/equipment/loadouts/{loadout_id}",
        "/api/v1/equipment/equip",
        "/api/v1/equipment/unequip",
        "/api/v1/equipment/swap",
        "/api/v1/equipment/stats",
        "/api/v1/loot/roll",
        "/api/v1/loot/history",
        "/api/v1/loot/claim",
    ]
    for path in expected_paths:
        assert path in paths, f"Missing route in OpenAPI schema: {path}"


def test_equipment_and_responses_error_mapping_edge_cases(client: TestClient, hunter_a, hunter_b):
    """Exercise error mapping on equipment, legacy endpoints, containers, and items."""
    _, headers_a = hunter_a
    _, headers_b = hunter_b
    missing_id = str(uuid.uuid4())

    # Equipment legacy & Sprint 6 error paths
    assert client.post(
        "/api/v1/equipment/equip",
        json={"inventory_item_id": missing_id, "slot": "weapon_main"},
        headers=headers_a,
    ).status_code == 404

    assert client.post(
        "/api/v1/equipment/unequip",
        json={"slot": "boots"},
        headers=headers_a,
    ).status_code == 404

    assert client.get(
        f"/api/v1/equipment/loadout?loadout_id={missing_id}",
        headers=headers_a,
    ).status_code == 404

    assert client.get(
        f"/api/v1/equipment?loadout_id={missing_id}",
        headers=headers_a,
    ).status_code == 404

    assert client.post(
        "/api/v1/equipment/consumables/use",
        json={"inventory_item_id": missing_id, "quantity": 1},
        headers=headers_a,
    ).status_code == 404

    assert client.put(
        f"/api/v1/equipment/loadouts/{missing_id}",
        json={"name": "Missing"},
        headers=headers_a,
    ).status_code == 404

    # Container missing (404) and unauthorized repair (404)
    assert client.get(
        f"/api/v1/inventory/containers/{missing_id}",
        headers=headers_a,
    ).status_code == 404

    assert client.post(
        f"/api/v1/inventory/items/{missing_id}/repair",
        json={"cost_paid": 10},
        headers=headers_a,
    ).status_code == 404

    # Verify map_domain_exception handles ValueError semantics and masks internal errors
    from starlette.requests import Request

    from app.api.responses import map_domain_exception

    scope = {"type": "http", "method": "GET", "path": "/test", "headers": []}
    req = Request(scope)
    assert map_domain_exception(req, ValueError("Resource not found")).status_code == 404
    assert map_domain_exception(req, ValueError("Access denied")).status_code == 403
    assert map_domain_exception(req, ValueError("Already exists conflict")).status_code == 409
    assert map_domain_exception(req, ValueError("Bad input")).status_code == 400
    internal_resp = map_domain_exception(req, RuntimeError("secret db password"))
    assert internal_resp.status_code == 500
    assert b"secret db password" not in internal_resp.body

    # Verify /items error branch returns masked 500 envelope
    with patch(
        "app.services.inventory_query_service.InventoryQueryService.list_item_catalog",
        side_effect=RuntimeError("boom"),
    ):
        err_items = client.get("/api/v1/items", headers=headers_a)
        assert err_items.status_code == 500
        assert err_items.json()["success"] is False
        assert "boom" not in err_items.text

    # Verify /items/{category}, /items/{rarity}, and /items/{id} error branch
    with patch(
        "app.services.inventory_query_service.InventoryQueryService.get_item_template",
        side_effect=RuntimeError("boom"),
    ):
        err_detail = client.get(f"/api/v1/items/{missing_id}", headers=headers_b)
        assert err_detail.status_code == 500

    with patch(
        "app.services.inventory_query_service.InventoryQueryService.list_item_catalog",
        side_effect=RuntimeError("boom"),
    ):
        assert client.get("/api/v1/items/category/weapon", headers=headers_a).status_code == 500
        assert client.get("/api/v1/items/rarity/Rare", headers=headers_a).status_code == 500

