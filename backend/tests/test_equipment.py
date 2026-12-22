"""Integration and unit tests for Equipment Loadouts, Inventory, and Loot System."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, get_password_hash
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.equipment import (
    EquipmentSlot,
    ItemTemplate,
    LootDropRule,
    LootTable,
    Rarity,
)
from app.models.user import HunterRank, InventoryItem, ItemType, Profile, User, UserRole
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.loot_repository import SQLAlchemyLootRepository
from app.services.equipment_service import (
    EquipmentCommandService,
    EquipmentQueryService,
)
from app.services.loot_service import LootService


@pytest.fixture
def test_user(db_session: Session) -> User:
    user = User(
        email=f"hunter_{uuid.uuid4().hex[:8]}@example.com",
        username=f"hunter_{uuid.uuid4().hex[:8]}",
        hashed_password=get_password_hash("Secret123!"),
        role=UserRole.PLAYER,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(
        user_id=user.id,
        level=10,
        power_score=1500,  # Rank D threshold
        streak=5,
    )
    db_session.add(profile)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def auth_headers(test_user: User) -> dict:
    token = create_access_token(subject=str(test_user.id), role=test_user.role.value)
    return {"Authorization": f"Bearer {token}"}


def test_equipment_slot_swapping(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyEquipmentRepository()
    cmd_service = EquipmentCommandService(equipment_repository=repo)
    query_service = EquipmentQueryService(equipment_repository=repo)

    # 1. Create two weapons
    sword1 = InventoryItem(
        user_id=test_user.id,
        item_name="Demon Slayer Sword",
        item_type=ItemType.WEAPON,
        rarity="Epic",
        power_bonus=150,
        properties={"rank_requirement": "E", "level_requirement": 1, "stat_modifiers": {"strength": 20}},
    )
    sword2 = InventoryItem(
        user_id=test_user.id,
        item_name="Knight Greatsword",
        item_type=ItemType.WEAPON,
        rarity="Rare",
        power_bonus=100,
        properties={"rank_requirement": "E", "level_requirement": 1, "stat_modifiers": {"strength": 10}},
    )

    repo.save_inventory_item(uow, sword1)
    repo.save_inventory_item(uow, sword2)
    db_session.commit()

    # 2. Equip sword1
    equipped1 = cmd_service.equip_item(uow, test_user.id, sword1.id, EquipmentSlot.WEAPON_MAIN)
    assert equipped1.is_equipped is True

    # 3. Equip sword2 into same slot -> should swap sword1 out
    equipped2 = cmd_service.equip_item(uow, test_user.id, sword2.id, EquipmentSlot.WEAPON_MAIN)
    assert equipped2.is_equipped is True

    db_session.refresh(sword1)
    assert sword1.is_equipped is False

    # 4. Verify loadout cumulative stats
    loadout = query_service.get_equipped_loadout(uow, test_user.id)
    assert loadout.total_equipment_power == 100
    assert loadout.cumulative_stat_bonuses.get("strength") == 10


def test_consumable_potion_usage(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyEquipmentRepository()
    cmd_service = EquipmentCommandService(equipment_repository=repo)

    potion = InventoryItem(
        user_id=test_user.id,
        item_name="Elixir of Strength",
        item_type=ItemType.CONSUMABLE,
        quantity=3,
        rarity="Rare",
        properties={"effect_type": "stat_buff", "stat_name": "strength", "effect_amount": 5},
    )
    repo.save_inventory_item(uow, potion)
    db_session.commit()

    result = cmd_service.use_consumable(uow, test_user.id, potion.id, quantity=2)
    assert result.amount == 10
    assert result.remaining_quantity == 1


def test_loot_service_generation(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    eq_repo = SQLAlchemyEquipmentRepository()
    loot_repo = SQLAlchemyLootRepository()
    loot_service = LootService(loot_repository=loot_repo, equipment_repository=eq_repo)

    # 1. Create item template
    template = ItemTemplate(
        name="Kasaka's Venom Fang",
        description="Dagger forged from Kasaka's tooth",
        item_type=ItemType.WEAPON,
        rarity=Rarity.RARE,
        slot=EquipmentSlot.WEAPON_MAIN,
        rank_requirement=HunterRank.E,
        level_requirement=1,
        base_power_bonus=80,
        stat_modifiers={"agility": 15},
    )
    uow.db.add(template)
    uow.db.flush()

    # 2. Create loot table & drop rule
    table = LootTable(name="C-Rank Gate Boss Table", rank_requirement=HunterRank.C)
    uow.db.add(table)
    uow.db.flush()

    rule = LootDropRule(
        loot_table_id=table.id,
        item_template_id=template.id,
        drop_chance=1.0,  # Guaranteed drop for test
        min_quantity=1,
        max_quantity=1,
    )
    uow.db.add(rule)
    db_session.commit()

    # 3. Grant loot drop
    response = loot_service.generate_and_grant_loot(uow, test_user.id, table.id, source="dungeon_boss")
    assert len(response.dropped_items) == 1
    assert response.dropped_items[0].name == "Kasaka's Venom Fang"


def test_equipment_api_endpoints(client: TestClient, auth_headers: dict, db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyEquipmentRepository()

    armor = InventoryItem(
        user_id=test_user.id,
        item_name="Monarch Shadow Armor",
        item_type=ItemType.ARMOR,
        rarity="Legendary",
        power_bonus=300,
        properties={"rank_requirement": "E", "level_requirement": 1, "stat_modifiers": {"vitality": 40}},
    )
    repo.save_inventory_item(uow, armor)
    db_session.commit()

    # 1. GET /api/v1/equipment/items
    res_items = client.get("/api/v1/equipment/items", headers=auth_headers)
    assert res_items.status_code == 200
    assert len(res_items.json()) >= 1

    # 2. POST /api/v1/equipment/equip
    res_equip = client.post(
        "/api/v1/equipment/equip",
        json={"inventory_item_id": str(armor.id), "slot": "chest"},
        headers=auth_headers,
    )
    assert res_equip.status_code == 200
    assert res_equip.json()["is_equipped"] is True

    # 3. GET /api/v1/equipment/loadout
    res_loadout = client.get("/api/v1/equipment/loadout", headers=auth_headers)
    assert res_loadout.status_code == 200
    assert res_loadout.json()["total_equipment_power"] == 300

    # 4. POST /api/v1/equipment/unequip
    res_unequip = client.post(
        "/api/v1/equipment/unequip",
        json={"slot": "chest"},
        headers=auth_headers,
    )
    assert res_unequip.status_code == 200
    assert res_unequip.json()["is_equipped"] is False
