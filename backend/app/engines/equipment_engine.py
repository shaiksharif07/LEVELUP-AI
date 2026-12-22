"""Pure domain engine managing Equipment loadouts, slot compatibility, and stat aggregation."""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.equipment import EquipmentSlot
from app.models.user import InventoryItem, ItemType


VALID_SLOT_TYPES: Dict[EquipmentSlot, List[ItemType]] = {
    EquipmentSlot.WEAPON_MAIN: [ItemType.WEAPON],
    EquipmentSlot.WEAPON_OFF: [ItemType.WEAPON, ItemType.ARMOR],  # Shields / Offhand weapons
    EquipmentSlot.HELMET: [ItemType.ARMOR],
    EquipmentSlot.CHEST: [ItemType.ARMOR],
    EquipmentSlot.GLOVES: [ItemType.ARMOR],
    EquipmentSlot.LEGS: [ItemType.ARMOR],
    EquipmentSlot.BOOTS: [ItemType.ARMOR],
    EquipmentSlot.RING: [ItemType.ARMOR, ItemType.ARTIFACT],
    EquipmentSlot.NECKLACE: [ItemType.ARMOR, ItemType.ARTIFACT],
    EquipmentSlot.ARTIFACT_SLOT_1: [ItemType.ARTIFACT],
    EquipmentSlot.ARTIFACT_SLOT_2: [ItemType.ARTIFACT],
}


@dataclass
class EquipmentOperationPayload:
    equipped_item: InventoryItem
    unequipped_item: Optional[InventoryItem]
    slot: EquipmentSlot


class EquipmentEngine:
    """Pure domain engine governing equipment state transitions and stat calculations."""

    def equip_item(
        self,
        item: InventoryItem,
        target_slot: EquipmentSlot,
        currently_equipped_in_slot: Optional[InventoryItem] = None,
        sync_global_state: bool = True,
    ) -> EngineResult[EquipmentOperationPayload]:
        """Validate and execute equipping an item into a specified loadout slot."""
        valid_types = VALID_SLOT_TYPES.get(target_slot, [])
        if item.item_type not in valid_types:
            allowed_names = [t.value for t in valid_types]
            return EngineResult.fail(
                error=f"Item type '{item.item_type.value}' cannot be equipped into slot '{target_slot.value}'. Allowed types: {allowed_names}.",
                code="INVALID_SLOT_TYPE",
            )

        unequipped_item: Optional[InventoryItem] = None
        events: List[Any] = []

        # Swap out item currently in slot if present
        if currently_equipped_in_slot and currently_equipped_in_slot.id != item.id:
            if sync_global_state:
                currently_equipped_in_slot.is_equipped = False
                props_old = dict(currently_equipped_in_slot.properties or {})
                props_old.pop("slot", None)
                currently_equipped_in_slot.properties = props_old
            unequipped_item = currently_equipped_in_slot

        # Mutate global item flags only when updating default/active loadout
        if sync_global_state:
            item.is_equipped = True
            props = dict(item.properties or {})
            props["slot"] = target_slot.value
            item.properties = props

        payload = EquipmentOperationPayload(
            equipped_item=item,
            unequipped_item=unequipped_item,
            slot=target_slot,
        )

        return EngineResult.ok(data=payload, events=events)

    def unequip_item(
        self, item: InventoryItem, sync_global_state: bool = True
    ) -> EngineResult[InventoryItem]:
        """Unequip an item and clear its assigned equipment slot."""
        if sync_global_state and not item.is_equipped:
            return EngineResult.fail(
                error=f"Item '{item.item_name}' is not currently equipped.",
                code="ITEM_NOT_EQUIPPED",
            )

        if sync_global_state:
            item.is_equipped = False
            props = dict(item.properties or {})
            props.pop("slot", None)
            item.properties = props

        return EngineResult.ok(data=item)

    def calculate_cumulative_stats(
        self, equipped_items: List[InventoryItem], trust_list: bool = False
    ) -> Dict[str, int]:
        """Calculate aggregate attribute bonuses provided by all currently equipped gear."""
        totals: Dict[str, int] = {
            "strength": 0,
            "agility": 0,
            "intelligence": 0,
            "perception": 0,
            "vitality": 0,
            "hp": 0,
            "mp": 0,
            "power": 0,
        }

        for item in equipped_items:
            if not trust_list and not item.is_equipped:
                continue

            totals["power"] += item.power_bonus

            # Inspect stat_modifiers inside item properties
            props = item.properties or {}
            stat_mods = props.get("stat_modifiers", {})
            if isinstance(stat_mods, dict):
                for stat_name, val in stat_mods.items():
                    if isinstance(val, (int, float)):
                        norm_key = str(stat_name).lower()
                        totals[norm_key] = totals.get(norm_key, 0) + int(val)

            # Include affixes stats
            if hasattr(item, "affixes") and item.affixes:
                for affix in item.affixes:
                    norm_key = affix.stat_name.lower()
                    totals[norm_key] = totals.get(norm_key, 0) + int(affix.value)

        return totals

    def compare_items(
        self, item_a: InventoryItem, item_b: InventoryItem
    ) -> Dict[str, Any]:
        """Compare stats between two items."""
        stats_a = self.calculate_cumulative_stats([item_a])
        stats_b = self.calculate_cumulative_stats([item_b])

        diff: Dict[str, int] = {}
        all_keys = set(stats_a.keys()).union(stats_b.keys())
        for key in all_keys:
            val_a = stats_a.get(key, 0)
            val_b = stats_b.get(key, 0)
            diff[key] = val_b - val_a

        return {
            "item_a": item_a.item_name,
            "item_b": item_b.item_name,
            "power_diff": item_b.power_bonus - item_a.power_bonus,
            "stat_diff": diff,
        }
