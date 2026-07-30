"""Pydantic v2 schemas for Equipment, Weapons, Armor, Consumables, and Loot."""

import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.equipment import ConsumableEffectType, EquipmentSlot, Rarity
from app.models.user import HunterRank, ItemType


class StatBonusSchema(BaseModel):
    """Schema representing attribute bonuses provided by gear."""

    strength: int = 0
    agility: int = 0
    intelligence: int = 0
    perception: int = 0
    vitality: int = 0
    hp: int = 0
    mp: int = 0
    power: int = 0


class ItemTemplateSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    item_type: ItemType
    rarity: Rarity
    slot: Optional[EquipmentSlot] = None
    rank_requirement: HunterRank
    level_requirement: int
    base_power_bonus: int
    stat_modifiers: Dict[str, int] = Field(default_factory=dict)
    properties: Dict[str, Any] = Field(default_factory=dict)


class InventoryItemSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    item_name: str
    item_type: ItemType
    quantity: int
    rarity: str
    power_bonus: int
    is_equipped: bool
    slot: Optional[EquipmentSlot] = None
    properties: Dict[str, Any] = Field(default_factory=dict)


class EquipRequest(BaseModel):
    """Request payload to equip an inventory item into a slot."""

    inventory_item_id: uuid.UUID
    slot: EquipmentSlot


class UnequipRequest(BaseModel):
    """Request payload to unequip an item from a slot."""

    slot: EquipmentSlot


class UseConsumableRequest(BaseModel):
    """Request payload to consume a potion or buff item."""

    inventory_item_id: uuid.UUID
    quantity: int = Field(default=1, ge=1)


class EquippedItemSlotDetail(BaseModel):
    slot: EquipmentSlot
    item: Optional[InventoryItemSchema] = None


class EquippedLoadoutResponse(BaseModel):
    """Response containing currently equipped gear and cumulative stat bonuses."""

    hunter_id: uuid.UUID
    equipped_items: List[EquippedItemSlotDetail]
    cumulative_stat_bonuses: Dict[str, int]
    total_equipment_power: int


class LootDropItemSchema(BaseModel):
    item_template_id: uuid.UUID
    name: str
    item_type: ItemType
    rarity: Rarity
    quantity: int


class LootDropResponse(BaseModel):
    hunter_id: uuid.UUID
    source: str
    dropped_items: List[LootDropItemSchema]


class ConsumableUsageResultSchema(BaseModel):
    hunter_id: uuid.UUID
    item_name: str
    effect_type: ConsumableEffectType
    amount: int
    remaining_quantity: int
    message: str
