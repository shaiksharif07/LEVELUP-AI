"""Unit & Integration Test Suite for Sprint 6 - Module 2: Repositories."""

from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.equipment import (
    Equipment,
    EquipmentSlot,
    HunterRank,
    ItemTemplate,
    Loadout,
    Rarity,
)
from app.models.inventory import InventoryContainer
from app.models.item import BoundStatus, ContainerType, ItemCategory
from app.models.user import InventoryItem, ItemType, User
from app.repositories.container_repository import SQLAlchemyContainerRepository
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.inventory_repository import SQLAlchemyInventoryRepository
from app.repositories.item_repository import SQLAlchemyItemRepository


def test_item_repository_crud(db_session):
    """Test ItemRepository save, get_by_id, get_by_name, list_templates, and delete."""
    uow = SQLAlchemyUnitOfWork(db_session)
    item_repo = SQLAlchemyItemRepository()

    template = ItemTemplate(
        name="Demon Monarch Blade Proto",
        description="Catalog prototype for S-rank daggers.",
        category=ItemCategory.WEAPON,
        item_type=ItemType.WEAPON,
        rarity=Rarity.LEGENDARY,
        slot=EquipmentSlot.WEAPON_MAIN,
        rank_requirement=HunterRank.S,
    )
    with uow:
        item_repo.save(uow, template)

    with uow:
        fetched = item_repo.get_by_id(uow, template.id)
        assert fetched is not None
        assert fetched.name == "Demon Monarch Blade Proto"

        by_name = item_repo.get_by_name(uow, "Demon Monarch Blade Proto")
        assert by_name is not None
        assert by_name.id == template.id

        templates = item_repo.list_templates(uow, category=ItemCategory.WEAPON, rarity=Rarity.LEGENDARY)
        assert len(templates) >= 1

    with uow:
        deleted = item_repo.delete(uow, template.id)
        assert deleted is True

    with uow:
        refetched = item_repo.get_by_id(uow, template.id)
        assert refetched is None


def test_container_repository_crud(db_session):
    """Test ContainerRepository save, get_by_id, get_player_main_container, and list_containers_by_owner."""
    uow = SQLAlchemyUnitOfWork(db_session)
    container_repo = SQLAlchemyContainerRepository()

    user = User(username="repo_user1", email="repo_1@levelup.ai", hashed_password="hashed_password")
    db_session.add(user)
    db_session.commit()

    main_bag = InventoryContainer(
        owner_id=user.id,
        container_type=ContainerType.PLAYER_INVENTORY,
        name="Main Bag",
        slot_capacity=60,
    )
    vault = InventoryContainer(
        owner_id=user.id,
        container_type=ContainerType.VAULT,
        name="Personal Vault",
        slot_capacity=200,
    )
    with uow:
        container_repo.save(uow, main_bag)
        container_repo.save(uow, vault)

    with uow:
        fetched_main = container_repo.get_player_main_container(uow, user.id)
        assert fetched_main is not None
        assert fetched_main.name == "Main Bag"

        containers = container_repo.list_containers_by_owner(uow, user.id)
        assert len(containers) == 2

        deleted = container_repo.delete(uow, vault.id)
        assert deleted is True


def test_inventory_repository_queries(db_session):
    """Test InventoryRepository save, get_by_serial_number, find_matching_stackable_items, and list_user_inventory."""
    uow = SQLAlchemyUnitOfWork(db_session)
    inv_repo = SQLAlchemyInventoryRepository()

    user = User(username="repo_user2", email="repo_2@levelup.ai", hashed_password="hashed_password")
    template = ItemTemplate(name="Healing Potion X", description="Restores 500 HP", item_type=ItemType.CONSUMABLE, category=ItemCategory.CONSUMABLE)
    db_session.add_all([user, template])
    db_session.commit()

    potion_stack = InventoryItem(
        user_id=user.id,
        template_id=template.id,
        item_name="Healing Potion X",
        item_type=ItemType.CONSUMABLE,
        category=ItemCategory.CONSUMABLE,
        quantity=5,
        max_stack_size=20,
        is_stackable=True,
        bound_status=BoundStatus.UNBOUND,
    )
    with uow:
        inv_repo.save(uow, potion_stack)

    with uow:
        by_id = inv_repo.get_by_id(uow, potion_stack.id)
        assert by_id is not None
        assert by_id.quantity == 5

        by_serial = inv_repo.get_by_serial_number(uow, potion_stack.serial_number)
        assert by_serial is not None
        assert by_serial.id == potion_stack.id

        matching = inv_repo.find_matching_stackable_items(uow, user.id, template.id)
        assert len(matching) == 1
        assert matching[0].quantity == 5

        user_items = inv_repo.list_user_inventory(uow, user.id, category=ItemCategory.CONSUMABLE)
        assert len(user_items) == 1


def test_equipment_repository_loadouts(db_session):
    """Test EquipmentRepository loadouts, equipment slots, and equipped items query."""
    uow = SQLAlchemyUnitOfWork(db_session)
    eq_repo = SQLAlchemyEquipmentRepository()

    user = User(username="repo_user3", email="repo_3@levelup.ai", hashed_password="hashed_password")
    db_session.add(user)
    db_session.commit()

    loadout = Loadout(user_id=user.id, name="Shadow Raid Build", is_default=True)
    with uow:
        eq_repo.save_loadout(uow, loadout)

    weapon = InventoryItem(
        user_id=user.id,
        item_name="Baruka's Dagger",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        is_equipped=True,
        properties={"slot": EquipmentSlot.WEAPON_MAIN.value},
    )
    db_session.add(weapon)
    db_session.commit()

    equipment_slot = Equipment(
        user_id=user.id,
        loadout_id=loadout.id,
        slot=EquipmentSlot.WEAPON_MAIN,
        inventory_item_id=weapon.id,
    )
    with uow:
        eq_repo.save_equipment_slot(uow, equipment_slot)

    with uow:
        default_loadout = eq_repo.get_user_default_loadout(uow, user.id)
        assert default_loadout is not None
        assert default_loadout.name == "Shadow Raid Build"

        loadouts = eq_repo.list_user_loadouts(uow, user.id)
        assert len(loadouts) == 1

        equipped_weapon = eq_repo.get_equipped_item_in_slot(uow, user.id, EquipmentSlot.WEAPON_MAIN, loadout_id=loadout.id)
        assert equipped_weapon is not None
        assert equipped_weapon.item_name == "Baruka's Dagger"

        equipped_list = eq_repo.list_equipped_items(uow, user.id, loadout_id=loadout.id)
        assert len(equipped_list) == 1
        assert equipped_list[0].id == weapon.id
