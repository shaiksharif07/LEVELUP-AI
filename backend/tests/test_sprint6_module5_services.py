"""Unit & Integration tests for Sprint 6 - Module 5: CQRS Application Services."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.equipment import EquipmentSlot
from app.models.item import ItemCategory
from app.models.user import HunterClass, ItemType, Profile, User
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.services.equipment_service import EquipmentCommandService
from app.services.inventory_command_service import InventoryCommandService
from app.services.inventory_query_service import InventoryQueryService


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    yield session
    session.close()


def test_inventory_command_and_query_services(db_session):
    """Test InventoryCommandService mutations and InventoryQueryService reads."""
    uow = SQLAlchemyUnitOfWork(db=db_session)
    cmd_service = InventoryCommandService()
    query_service = InventoryQueryService()

    with uow:
        user = User(username="shadow_master", email="shadow_master@levelup.ai", hashed_password="hashed_pw")
        uow.db.add(user)
        uow.commit()

        user_id = user.id

    # 1. Add item
    item1 = cmd_service.add_item(
        uow=uow,
        user_id=user_id,
        item_name="Health Elixir",
        item_type=ItemType.CONSUMABLE,
        category=ItemCategory.CONSUMABLE,
        quantity=5,
        weight=0.5,
    )
    assert item1.id is not None
    assert item1.quantity == 5

    # 2. Query inventory
    inventory = query_service.get_inventory(uow, user_id)
    assert len(inventory) == 1
    assert inventory[0].item_name == "Health Elixir"

    # 3. Add second stackable item and merge
    item2 = cmd_service.add_item(
        uow=uow,
        user_id=user_id,
        item_name="Health Elixir",
        item_type=ItemType.CONSUMABLE,
        category=ItemCategory.CONSUMABLE,
        quantity=3,
        weight=0.5,
    )
    merged = cmd_service.merge_stacks(uow, user_id, source_item_id=item2.id, target_item_id=item1.id)
    assert merged.quantity == 8

    # 4. Toggle favorite and lock
    is_fav = cmd_service.toggle_favorite(uow, user_id, item1.id)
    assert is_fav is True
    is_locked = cmd_service.toggle_lock(uow, user_id, item1.id)
    assert is_locked is True

    # 5. Query weight summary
    summary = query_service.get_weight_summary(uow, user_id, max_weight=50.0)
    assert summary["total_weight"] == 4.0  # 8 * 0.5kg
    assert summary["state"] == "normal"


def test_equipment_command_service(db_session):
    """Test EquipmentCommandService equip and unequip workflows."""
    uow = SQLAlchemyUnitOfWork(db=db_session)
    eq_repo = SQLAlchemyEquipmentRepository()
    eq_service = EquipmentCommandService(equipment_repository=eq_repo)
    inv_service = InventoryCommandService()

    with uow:
        user = User(username="monarch", email="monarch@levelup.ai", hashed_password="hashed_pw")
        uow.db.add(user)
        uow.commit()

        user_id = user.id
        profile = Profile(user_id=user_id, level=50, class_type=HunterClass.WARRIOR)
        uow.db.add(profile)
        uow.commit()

    weapon = inv_service.add_item(
        uow=uow,
        user_id=user_id,
        item_name="Monarch Dagger",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=1,
        power_bonus=250,
    )

    # Equip weapon
    equipped_item = eq_service.equip_item(uow, user_id, weapon.id, EquipmentSlot.WEAPON_MAIN)
    assert equipped_item.is_equipped is True

    # Unequip weapon
    unequipped_item = eq_service.unequip_item(uow, user_id, EquipmentSlot.WEAPON_MAIN)
    assert unequipped_item.is_equipped is False
