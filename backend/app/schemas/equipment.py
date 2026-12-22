"""Pydantic v2 schemas for Equipment, Weapons, Armor, Consumables, Loadouts, and Loot."""

import uuid
from datetime import datetime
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

    model_config = ConfigDict(extra="forbid")

    inventory_item_id: uuid.UUID
    slot: EquipmentSlot
    loadout_id: Optional[uuid.UUID] = None


class UnequipRequest(BaseModel):
    """Request payload to unequip an item from a slot."""

    model_config = ConfigDict(extra="forbid")

    slot: EquipmentSlot
    loadout_id: Optional[uuid.UUID] = None


class SwapEquipmentRequest(BaseModel):
    """Request payload to atomically swap an inventory item into an equipment slot."""

    model_config = ConfigDict(extra="forbid")

    inventory_item_id: uuid.UUID
    slot: EquipmentSlot
    loadout_id: Optional[uuid.UUID] = None


class SwapEquipmentResponse(BaseModel):
    """Result payload after swapping equipment in a slot."""

    slot: EquipmentSlot
    equipped_item: InventoryItemSchema
    unequipped_item: Optional[InventoryItemSchema] = None
    total_equipment_power: int
    cumulative_stat_bonuses: Dict[str, int]


class LoadoutCreateRequest(BaseModel):
    """Request payload to create a named equipment loadout."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=100)
    is_default: bool = False


class LoadoutUpdateRequest(BaseModel):
    """Request payload to update a named equipment loadout."""

    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    is_default: Optional[bool] = None


class LoadoutResponse(BaseModel):
    """Public DTO representing a named equipment loadout."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    is_default: bool
    equipped_items: List["EquippedItemSlotDetail"] = Field(default_factory=list)
    total_equipment_power: int = 0
    created_at: datetime
    updated_at: datetime


class EquipmentStatsResponse(BaseModel):
    """Aggregated equipment stats including durability penalties."""

    hunter_id: uuid.UUID
    equipped_count: int
    total_equipment_power: int
    effective_equipment_power: int
    broken_items_count: int
    cumulative_stat_bonuses: Dict[str, int]


class UseConsumableRequest(BaseModel):
    """Request payload to consume a potion or buff item."""

    model_config = ConfigDict(extra="forbid")

    inventory_item_id: uuid.UUID
    quantity: int = Field(default=1, ge=1)


class UseConsumableByPathRequest(BaseModel):
    """Request payload for /inventory/consumables/{item_id}/use."""

    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(default=1, ge=1, le=999)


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


LoadoutResponse.model_rebuild()
