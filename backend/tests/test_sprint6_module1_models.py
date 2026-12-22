from app.models.equipment import (
    Equipment,
    EquipmentSlot,
    HunterRank,
    ItemTemplate,
    Loadout,
    Rarity,
)
from app.models.inventory import InventoryContainer, ItemAffix
from app.models.item import (
    BoundStatus,
    ContainerType,
    ContainerVisibility,
    ItemCategory,
    ItemStats,
)
from app.models.user import InventoryItem, ItemType, User


def test_item_stats_value_object():
    """Test ItemStats value object initialization, serialization, and deserialization."""
    stats = ItemStats(
        attack=150,
        magic_attack=50,
        defense=80,
        magic_defense=40,
        critical_chance=0.15,
        critical_damage=1.5,
        weight=3.5,
        max_durability=120,
    )
    assert stats.attack == 150
    assert stats.weight == 3.5

    d = stats.to_dict()
    assert d["attack"] == 150
    assert d["weight"] == 3.5

    reconstructed = ItemStats.from_dict(d)
    assert reconstructed == stats

    empty_stats = ItemStats.from_dict(None)
    assert empty_stats.attack == 0
    assert empty_stats.weight == 1.0


def test_inventory_container_model(db_session):
    """Test InventoryContainer database creation and relationship with User."""
    user = User(username="s6_user1", email="s6_1@levelup.ai", hashed_password="hashed_password")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    container = InventoryContainer(
        owner_id=user.id,
        container_type=ContainerType.PLAYER_INVENTORY,
        visibility=ContainerVisibility.PRIVATE,
        name="Main Bag",
        slot_capacity=60,
        weight_capacity=150.0,
    )
    db_session.add(container)
    db_session.commit()
    db_session.refresh(container)

    assert container.id is not None
    assert container.owner_id == user.id
    assert container.container_type == ContainerType.PLAYER_INVENTORY
    assert container.slot_capacity == 60


def test_item_template_prototype_catalog(db_session):
    """Test ItemTemplate creation with enterprise Sprint 6 prototype catalog fields."""
    template = ItemTemplate(
        name="Demon King's Dagger Template",
        description="Catalog prototype for legendary daggers.",
        category=ItemCategory.WEAPON,
        item_type=ItemType.WEAPON,
        rarity=Rarity.LEGENDARY,
        slot=EquipmentSlot.WEAPON_MAIN,
        rank_requirement=HunterRank.A,
        level_requirement=25,
        base_power_bonus=200,
        weight=2.5,
        max_durability=200,
        max_stack=1,
        icon="dagger_legendary",
        base_stats={"attack": 220, "critical_chance": 0.2},
        tags={"element": "darkness", "type": "dagger"},
    )
    db_session.add(template)
    db_session.commit()
    db_session.refresh(template)

    assert template.id is not None
    assert template.category == ItemCategory.WEAPON
    assert template.weight == 2.5
    assert template.base_stats["attack"] == 220


def test_inventory_item_instance_and_affixes(db_session):
    """Test owned physical InventoryItem creation, serial number, grid positions, and affixes."""
    user = User(username="s6_user2", email="s6_2@levelup.ai", hashed_password="hashed_password")
    db_session.add(user)
    db_session.commit()

    container = InventoryContainer(owner_id=user.id, container_type=ContainerType.PLAYER_INVENTORY)
    template = ItemTemplate(
        name="Shadow Sword Proto",
        description="Prototype sword",
        item_type=ItemType.WEAPON,
        rarity=Rarity.RARE,
    )
    db_session.add_all([container, template])
    db_session.commit()

    item = InventoryItem(
        user_id=user.id,
        container_id=container.id,
        template_id=template.id,
        item_name="Shadow Monarch's Longsword +3",
        category=ItemCategory.WEAPON,
        item_type=ItemType.WEAPON,
        quantity=1,
        rarity="Rare",
        power_bonus=150,
        slot_index=0,
        position_x=1,
        position_y=2,
        current_durability=95,
        max_durability=100,
        weight=4.0,
        enchant_level=3,
        bound_status=BoundStatus.BOUND_ON_EQUIP,
        tradeable=True,
        destroyable=True,
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)

    affix1 = ItemAffix(
        inventory_item_id=item.id,
        affix_type="STRENGTH_BOOST",
        stat_name="strength",
        value=15.0,
        rolled_value=15.0,
        min_value=10.0,
        max_value=20.0,
        tier=1,
    )
    db_session.add(affix1)
    db_session.commit()
    db_session.refresh(item)

    assert item.id is not None
    assert item.serial_number is not None
    assert item.position_x == 1
    assert item.bound_status == BoundStatus.BOUND_ON_EQUIP
    assert len(item.affixes) == 1
    assert item.affixes[0].stat_name == "strength"


def test_loadout_and_equipment_slot_mappings(db_session):
    """Test Loadout creation and Equipment loadout slot associations."""
    user = User(username="s6_user3", email="s6_3@levelup.ai", hashed_password="hashed_password")
    db_session.add(user)
    db_session.commit()

    loadout = Loadout(user_id=user.id, name="PvP Spec", is_default=True)
    db_session.add(loadout)
    db_session.commit()

    item = InventoryItem(
        user_id=user.id,
        item_name="Gloves of Haste",
        item_type=ItemType.ARMOR,
        category=ItemCategory.ARMOR,
    )
    db_session.add(item)
    db_session.commit()

    equipment = Equipment(
        user_id=user.id,
        loadout_id=loadout.id,
        slot=EquipmentSlot.GLOVES,
        inventory_item_id=item.id,
    )
    db_session.add(equipment)
    db_session.commit()
    db_session.refresh(loadout)

    assert loadout.id is not None
    assert len(loadout.equipment_slots) == 1
    assert loadout.equipment_slots[0].slot == EquipmentSlot.GLOVES
