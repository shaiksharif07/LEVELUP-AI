"""Unit tests for Sprint 6 - Module 3: Pure Domain Engines."""

from app.engines.durability_engine import DurabilityEngine
from app.engines.equipment_engine import EquipmentEngine
from app.engines.inventory_engine import InventoryEngine
from app.engines.loot_engine import LootContext, LootEngine, LootSource
from app.engines.stacking_engine import StackingEngine
from app.engines.weight_engine import EncumbranceState, WeightEngine
from app.models.equipment import (
    EquipmentSlot,
    ItemTemplate,
    LootDropRule,
    LootTable,
    Rarity,
)
from app.models.item import ItemCategory
from app.models.user import InventoryItem, ItemType


def test_inventory_engine():
    """Test InventoryEngine item addition, capacity overflow, sorting, and state toggles."""
    engine = InventoryEngine()
    item1 = InventoryItem(item_name="Health Potion", item_type=ItemType.CONSUMABLE, category=ItemCategory.CONSUMABLE, quantity=2, rarity="Common")
    item2 = InventoryItem(item_name="Shadow Dagger", item_type=ItemType.WEAPON, category=ItemCategory.WEAPON, quantity=1, rarity="Rare")

    res = engine.add_item_to_inventory([], item1, capacity=50)
    assert res.success is True
    assert item1.slot_index == 0

    full_items = [InventoryItem(item_name=f"Item {i}", item_type=ItemType.CONSUMABLE, category=ItemCategory.MATERIAL) for i in range(5)]
    res_overflow = engine.add_item_to_inventory(full_items, item2, capacity=5)
    assert res_overflow.success is False
    assert res_overflow.error_code == "INVENTORY_FULL"

    sort_res = engine.sort_inventory([item2, item1], sort_by="name")
    assert sort_res.success is True
    assert sort_res.data is not None
    assert sort_res.data[0].item_name == "Health Potion"

    fav_res = engine.toggle_favorite(item1)
    assert fav_res.data is True
    assert item1.is_favorite is True


def test_equipment_engine():
    """Test EquipmentEngine slot validation, item comparison, and stat calculations."""
    engine = EquipmentEngine()
    weapon = InventoryItem(item_name="Demon Blade", item_type=ItemType.WEAPON, category=ItemCategory.WEAPON, power_bonus=100, properties={"stat_modifiers": {"strength": 20}})
    armor = InventoryItem(item_name="Iron Chest", item_type=ItemType.ARMOR, category=ItemCategory.ARMOR, power_bonus=50, properties={"stat_modifiers": {"vitality": 15}})

    res_equip = engine.equip_item(weapon, EquipmentSlot.WEAPON_MAIN)
    assert res_equip.success is True
    assert weapon.is_equipped is True

    res_invalid = engine.equip_item(weapon, EquipmentSlot.HELMET)
    assert res_invalid.success is False
    assert res_invalid.error_code == "INVALID_SLOT_TYPE"

    totals = engine.calculate_cumulative_stats([weapon, armor])
    assert totals["power"] == 100
    assert totals["strength"] == 20

    comp = engine.compare_items(armor, weapon)
    assert comp["power_diff"] == 50


def test_stacking_engine():
    """Test StackingEngine stacking checks, stack merging, and stack splitting."""
    engine = StackingEngine()
    stack1 = InventoryItem(item_name="Mana Elixir", item_type=ItemType.CONSUMABLE, is_stackable=True, max_stack_size=20, quantity=10)
    stack2 = InventoryItem(item_name="Mana Elixir", item_type=ItemType.CONSUMABLE, is_stackable=True, max_stack_size=20, quantity=5)

    assert engine.can_stack(stack1, stack2) is True

    merge_res = engine.merge_stacks(stack2, stack1)
    assert merge_res.success is True
    assert stack1.quantity == 15
    assert stack2.quantity == 0

    split_res = engine.split_stack(stack1, 5)
    assert split_res.success is True
    assert stack1.quantity == 10


def test_weight_engine():
    """Test WeightEngine total weight calculation and encumbrance states."""
    engine = WeightEngine()
    heavy_item = InventoryItem(item_name="Giant Hammer", weight=10.0, quantity=6)

    total_w = engine.calculate_total_weight([heavy_item])
    assert total_w == 60.0

    eval_normal = engine.evaluate_encumbrance(50.0, 100.0)
    assert eval_normal.data is not None
    assert eval_normal.data.state == EncumbranceState.NORMAL

    eval_overburdened = engine.evaluate_encumbrance(140.0, 100.0)
    assert eval_overburdened.data is not None
    assert eval_overburdened.data.state == EncumbranceState.OVERBURDENED
    assert eval_overburdened.data.movement_speed_penalty == 0.60


def test_durability_engine():
    """Test DurabilityEngine degradation, repair costs, and repair execution."""
    engine = DurabilityEngine()
    item = InventoryItem(item_name="Shadow Armor", current_durability=100, max_durability=100)

    deg_res = engine.degrade_durability(item, amount=30)
    assert deg_res.success is True
    assert item.current_durability == 70

    repair_cost = engine.calculate_repair_cost(item, cost_per_durability_point=5)
    assert repair_cost == 150

    repair_res = engine.repair_item(item, cost_paid=150)
    assert repair_res.success is True
    assert item.current_durability == 100


def test_loot_engine():
    """Test LootEngine loot rolling and procedural affix generation."""
    engine = LootEngine()
    proto = ItemTemplate(name="Shadow Sword", item_type=ItemType.WEAPON, rarity=Rarity.RARE)
    rule = LootDropRule(drop_chance=1.0, min_quantity=1, max_quantity=2, item_template=proto)
    loot_table = LootTable(name="C-Rank Gate Loot", drop_rules=[rule])

    ctx = LootContext(source=LootSource.DUNGEON, source_id="dungeon_123", streak_multiplier=1.2, luck_modifier=1.1, rng_seed=42)
    roll_res = engine.roll_loot(loot_table, context=ctx)
    assert roll_res.success is True
    assert roll_res.data is not None
    assert len(roll_res.data) == 1

    affixes = engine.generate_procedural_affixes(Rarity.RARE)
    assert len(affixes) == 2
