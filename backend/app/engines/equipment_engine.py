"""Pure domain engine managing Equipment loadouts, slot compatibility, and stat aggregation."""

import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.shared.results.engine_result import EngineResult
from app.models.equipment import EquipmentSlot
from app.models.user import InventoryItem, ItemType

MAX_ENCHANT_LEVEL = 15
ENCHANT_BONUS_PER_LEVEL = 0.05
SUPPORTED_COMBAT_STAT_KEYS: Set[str] = {
    "strength",
    "agility",
    "vitality",
    "intelligence",
    "perception",
    "luck",
    "attack_power",
    "magic_power",
    "defense",
    "magic_defense",
    "hp",
    "mp",
    "power",
}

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

    @staticmethod
    def compute_durability_multiplier(item: InventoryItem) -> float:
        """Mirror DurabilityEngine penalty tiers: 0.0 broken, 0.5 below 20%, 1.0 healthy."""
        if item.current_durability <= 0:
            return 0.0
        if item.max_durability > 0 and item.current_durability < (item.max_durability * 0.2):
            return 0.5
        return 1.0

    def calculate_effective_combat_bonuses(
        self,
        equipped_items: List[InventoryItem],
        *,
        owner_id: Optional[uuid.UUID] = None,
        slot_by_item_id: Optional[Dict[uuid.UUID, EquipmentSlot]] = None,
        trust_equipped_list: bool = False,
    ) -> Tuple[Dict[str, int], Dict[str, Any]]:
        """
        Aggregate combat-ready equipment bonuses with strict domain validation:
        - Ownership check (item.user_id == owner_id when provided)
        - Soft-delete exclusion (item.deleted_at is None)
        - Slot type validation (VALID_SLOT_TYPES)
        - Deduplication of items and ItemAffix records
        - Enchantment clamping [0, MAX_ENCHANT_LEVEL] (+5% per level on base power & stat_modifiers)
        - Durability penalty scaling (0.0 broken, 0.5 <20%, 1.0 healthy)
        """
        totals: Dict[str, int] = {k: 0 for k in SUPPORTED_COMBAT_STAT_KEYS}
        seen_item_ids: Set[uuid.UUID] = set()
        seen_affix_ids: Set[uuid.UUID] = set()
        counted_item_ids: List[str] = []
        broken_item_ids: List[str] = []
        skipped_item_ids: List[str] = []

        slot_map = slot_by_item_id or {}

        for item in equipped_items:
            if item.id in seen_item_ids:
                continue
            seen_item_ids.add(item.id)

            if owner_id is not None and item.user_id != owner_id:
                skipped_item_ids.append(str(item.id))
                continue
            if getattr(item, "deleted_at", None) is not None:
                skipped_item_ids.append(str(item.id))
                continue
            if not trust_equipped_list and not item.is_equipped:
                skipped_item_ids.append(str(item.id))
                continue

            # Validate slot compatibility when a slot assignment is known
            slot = slot_map.get(item.id)
            if slot is None and isinstance(item.properties, dict):
                raw_slot = item.properties.get("slot")
                if raw_slot:
                    try:
                        slot = EquipmentSlot(raw_slot)
                    except ValueError:
                        skipped_item_ids.append(str(item.id))
                        continue
            if slot is not None:
                allowed = VALID_SLOT_TYPES.get(slot, [])
                if item.item_type not in allowed:
                    skipped_item_ids.append(str(item.id))
                    continue

            dur_mult = self.compute_durability_multiplier(item)
            if dur_mult <= 0.0:
                broken_item_ids.append(str(item.id))
                continue

            raw_enchant = int(getattr(item, "enchant_level", 0) or 0)
            clamped_enchant = max(0, min(MAX_ENCHANT_LEVEL, raw_enchant))
            enhance_mult = 1.0 + (clamped_enchant * ENCHANT_BONUS_PER_LEVEL)
            effective_mult = enhance_mult * dur_mult

            if item.power_bonus:
                totals["power"] += int(round(item.power_bonus * effective_mult))

            props = item.properties or {}
            stat_mods = props.get("stat_modifiers")
            if isinstance(stat_mods, dict):
                for stat_name, val in stat_mods.items():
                    if isinstance(val, bool) or not isinstance(val, (int, float)):
                        continue
                    norm_key = str(stat_name).lower()
                    if norm_key in SUPPORTED_COMBAT_STAT_KEYS:
                        totals[norm_key] += int(round(float(val) * effective_mult))

            # Flat ItemAffix bonuses scaled by durability only (deduplicated by affix.id)
            for affix in getattr(item, "affixes", None) or []:
                if getattr(affix, "id", None) is not None:
                    if affix.id in seen_affix_ids:
                        continue
                    seen_affix_ids.add(affix.id)
                if getattr(affix, "is_percentage", False):
                    continue
                norm_key = str(affix.stat_name).lower()
                if norm_key in SUPPORTED_COMBAT_STAT_KEYS:
                    totals[norm_key] += int(round(float(affix.value) * dur_mult))

            counted_item_ids.append(str(item.id))

        metadata: Dict[str, Any] = {
            "equipped_item_ids": sorted(counted_item_ids),
            "broken_item_ids": sorted(broken_item_ids),
            "skipped_item_ids": sorted(skipped_item_ids),
            "max_enchant_level": MAX_ENCHANT_LEVEL,
            "enchant_bonus_per_level": ENCHANT_BONUS_PER_LEVEL,
        }
        return totals, metadata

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
