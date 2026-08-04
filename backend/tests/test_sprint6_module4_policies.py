"""Unit tests for Sprint 6 - Module 4: Domain Policies."""

from app.models.inventory import InventoryContainer
from app.models.item import BoundStatus, ItemCategory
from app.models.user import HunterClass, InventoryItem, ItemType, Profile
from app.policies.crafting_policy import CraftingPolicy
from app.policies.equipment_policy import EquipmentPolicy
from app.policies.inventory_capacity_policy import InventoryCapacityPolicy
from app.policies.trading_policy import TradingPolicy
from app.policies.weight_limit_policy import WeightLimitPolicy


def test_equipment_policy():
    """Test EquipmentPolicy rank and level evaluations."""
    policy = EquipmentPolicy()
    profile = Profile(level=30, class_type=HunterClass.WARRIOR)
    profile.power_score = 5000  # S-rank

    item = InventoryItem(
        item_name="Demon King Dagger",
        item_type=ItemType.WEAPON,
        properties={"rank_requirement": "S", "level_requirement": 25},
    )

    decision = policy.evaluate(profile, item)
    assert decision.granted is True

    item_high_lvl = InventoryItem(
        item_name="Monarch Spear",
        item_type=ItemType.WEAPON,
        properties={"rank_requirement": "E", "level_requirement": 50},
    )
    decision_deny = policy.evaluate(profile, item_high_lvl)
    assert decision_deny.granted is False
    assert decision_deny.code == "INSUFFICIENT_LEVEL"


def test_inventory_capacity_policy():
    """Test InventoryCapacityPolicy slot capacity checks."""
    policy = InventoryCapacityPolicy()
    container = InventoryContainer(slot_capacity=10)
    container.items = [InventoryItem(item_name=f"Item {i}", item_type=ItemType.CONSUMABLE, category=ItemCategory.MATERIAL) for i in range(10)]

    decision_full = policy.evaluate(container, request=1)
    assert decision_full.granted is False
    assert decision_full.code == "CONTAINER_FULL"

    container.slot_capacity = 20
    decision_allow = policy.evaluate(container, request=1)
    assert decision_allow.granted is True


def test_weight_limit_policy():
    """Test WeightLimitPolicy weight capacity evaluations."""
    policy = WeightLimitPolicy()
    container = InventoryContainer(current_weight=90.0, max_weight=100.0)

    decision_pass = policy.evaluate(container, request=5.0)
    assert decision_pass.granted is True

    decision_deny = policy.evaluate(container, request=15.0)
    assert decision_deny.granted is False
    assert decision_deny.code == "WEIGHT_CAPACITY_EXCEEDED"


def test_trading_policy():
    """Test TradingPolicy trade eligibility evaluations."""
    policy = TradingPolicy()
    tradeable_item = InventoryItem(
        item_name="Steel Sword",
        tradeable=True,
        is_locked=False,
        is_equipped=False,
        bound_status=BoundStatus.UNBOUND,
        category=ItemCategory.WEAPON,
    )
    assert policy.evaluate(tradeable_item).granted is True

    soulbound_item = InventoryItem(
        item_name="Shadow Monarch Crown",
        tradeable=True,
        bound_status=BoundStatus.SOULBOUND,
        category=ItemCategory.ARMOR,
    )
    decision_bound = policy.evaluate(soulbound_item)
    assert decision_bound.granted is False
    assert decision_bound.code == "ITEM_BOUND"

    quest_item = InventoryItem(
        item_name="C-Rank Gate Key",
        tradeable=True,
        bound_status=BoundStatus.UNBOUND,
        category=ItemCategory.QUEST_ITEM,
    )
    decision_quest = policy.evaluate(quest_item)
    assert decision_quest.granted is False
    assert decision_quest.code == "QUEST_ITEM_UNTRADEABLE"


def test_crafting_policy():
    """Test CraftingPolicy recipe requirements and material checks."""
    policy = CraftingPolicy()
    profile = Profile(level=20)
    iron_item = InventoryItem(item_name="Iron Ore", quantity=10, item_type=ItemType.CONSUMABLE, category=ItemCategory.MATERIAL)

    request_valid = {
        "required_level": 15,
        "required_materials": [{"name": "Iron Ore", "quantity": 5}],
        "inventory_items": [iron_item],
    }
    assert policy.evaluate(profile, request_valid).granted is True

    request_missing = {
        "required_level": 15,
        "required_materials": [{"name": "Dragon Scale", "quantity": 2}],
        "inventory_items": [iron_item],
    }
    decision_missing = policy.evaluate(profile, request_missing)
    assert decision_missing.granted is False
    assert decision_missing.code == "MISSING_CRAFTING_MATERIAL"
