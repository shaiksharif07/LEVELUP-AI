"""Pydantic v2 DTO schemas for Inventory Containers and item transfers."""

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.item import ContainerType, ContainerVisibility
from app.schemas.common import PaginationMeta
from app.schemas.inventory import InventoryItemResponseSchema


class ContainerCreateRequest(BaseModel):
    """Request payload to create a new player-owned inventory container."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=100)
    container_type: ContainerType = ContainerType.VAULT
    visibility: ContainerVisibility = ContainerVisibility.PRIVATE
    slot_capacity: int = Field(default=50, ge=1, le=500)
    weight_capacity: float = Field(default=100.0, gt=0.0, le=10000.0)


class ContainerResponse(BaseModel):
    """Public DTO representing an inventory container."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    container_type: ContainerType
    visibility: ContainerVisibility
    slot_capacity: int
    weight_capacity: float
    current_weight: float
    max_weight: float
    item_capacity: int
    item_count: int = 0
    created_at: datetime
    updated_at: datetime


class ContainerMoveItemRequest(BaseModel):
    """Request payload to move an inventory item into a target container."""

    model_config = ConfigDict(extra="forbid")

    item_id: uuid.UUID


class ContainerMoveItemResponse(BaseModel):
    """Result payload after moving an item into a target container."""

    item: InventoryItemResponseSchema
    source_container_id: Optional[uuid.UUID] = None
    target_container_id: uuid.UUID


class ContainerItemsResponse(BaseModel):
    """Paginated listing of items stored in a specific container."""

    container: ContainerResponse
    items: List[InventoryItemResponseSchema]
    pagination: PaginationMeta
