"""Pydantic v2 DTO schemas for Inventory Management."""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.item import BoundStatus, ItemCategory
from app.models.user import ItemType
from app.schemas.common import PaginationMeta


class AddItemRequest(BaseModel):
    """Request payload to add a new item instance to player inventory."""

    model_config = ConfigDict(extra="forbid")

    item_name: str = Field(..., min_length=1, max_length=100)
    item_type: ItemType
    category: ItemCategory = ItemCategory.MATERIAL
    quantity: int = Field(default=1, ge=1, le=9999)
    rarity: str = Field(default="Common", min_length=1, max_length=50)
    weight: float = Field(default=1.0, ge=0.0, le=10000.0)
    power_bonus: int = Field(default=0, ge=0, le=100000)
    is_stackable: bool = False
    properties: Dict[str, Any] = Field(default_factory=dict)
    container_id: Optional[uuid.UUID] = None


class RemoveItemRequest(BaseModel):
    """Legacy request payload to remove or decrement an item."""

    model_config = ConfigDict(extra="forbid")

    item_id: uuid.UUID
    quantity: int = Field(default=1, ge=1)


class MergeStacksRequest(BaseModel):
    """Request payload to merge two stackable inventory items."""

    model_config = ConfigDict(extra="forbid")

    source_item_id: uuid.UUID
    target_item_id: uuid.UUID


class SplitStackRequest(BaseModel):
    """Request payload to split a stack into a new stack."""

    model_config = ConfigDict(extra="forbid")

    split_quantity: int = Field(..., ge=1, le=9999)


class RepairItemRequest(BaseModel):
    """Request payload to repair an item's durability."""

    model_config = ConfigDict(extra="forbid")

    cost_paid: int = Field(..., ge=0)
    idempotency_key: Optional[str] = Field(None, min_length=1, max_length=128)


class InventoryItemResponseSchema(BaseModel):
    """Serialized public DTO for an inventory item (no raw ORM exposure)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    container_id: Optional[uuid.UUID] = None
    template_id: Optional[uuid.UUID] = None
    item_name: str
    item_type: ItemType
    category: Optional[ItemCategory] = None
    quantity: int
    max_stack_size: int
    is_stackable: bool = False
    slot_index: int = 0
    weight: float
    rarity: str
    power_bonus: int
    is_equipped: bool
    is_favorite: bool
    is_locked: bool
    tradeable: bool
    bound_status: BoundStatus
    current_durability: int
    max_durability: int
    properties: Dict[str, Any] = Field(default_factory=dict)
    acquired_source: str = "Loot"
    acquired_at: Optional[datetime] = None


class InventoryListResponse(BaseModel):
    """Paginated list of inventory items."""

    items: List[InventoryItemResponseSchema]
    pagination: PaginationMeta


class InventoryDeleteResponse(BaseModel):
    """Outcome of removing or deleting an inventory item."""

    item_id: uuid.UUID
    deleted: bool
    remaining_quantity: int = Field(ge=0)


class InventorySplitResponse(BaseModel):
    """Outcome of splitting a stack into source and new stacks."""

    source_item: InventoryItemResponseSchema
    new_stack: InventoryItemResponseSchema


class InventoryRepairResponse(BaseModel):
    """Outcome of repairing an item's durability."""

    item: InventoryItemResponseSchema
    cost_paid: int = Field(ge=0)
    repaired_points: int = Field(ge=0)


class InventoryCapacityResponse(BaseModel):
    """Summary of player inventory slot utilization and capacity."""

    used_slots: int = Field(ge=0)
    max_slots: int = Field(ge=1)
    available_slots: int = Field(ge=0)
    utilization_percentage: float = Field(ge=0.0)
    is_full: bool


class WeightSummaryResponse(BaseModel):
    """Summary of player inventory weight and encumbrance penalties."""

    total_weight: float
    max_weight: float
    weight_percentage: float
    state: str
    movement_speed_penalty: float
    combat_speed_penalty: float


class InventoryToggleResponse(BaseModel):
    """Result of toggling favorite or lock status on an inventory item."""

    item_id: uuid.UUID
    field: str
    value: bool


class RepairHistoryItemSchema(BaseModel):
    """Serialized durability repair history record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    inventory_item_id: uuid.UUID
    repaired_durability: int
    cost_gold: int
    repaired_at: datetime


class RepairHistoryListResponse(BaseModel):
    """Paginated repair history response payload."""

    items: List[RepairHistoryItemSchema]
    pagination: PaginationMeta


class TradeHistoryItemSchema(BaseModel):
    """Serialized player-to-player trade history record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sender_id: uuid.UUID
    receiver_id: uuid.UUID
    inventory_item_id: uuid.UUID
    traded_at: datetime


class TradeHistoryListResponse(BaseModel):
    """Paginated trade history response payload."""

    items: List[TradeHistoryItemSchema]
    pagination: PaginationMeta
