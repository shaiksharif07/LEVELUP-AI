"""Pydantic v2 DTO schemas for Item Catalog endpoints."""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.equipment import EquipmentSlot, Rarity
from app.models.item import ItemCategory
from app.models.user import HunterRank, ItemType
from app.schemas.common import PaginationMeta


class ItemTemplateResponse(BaseModel):
    """Public item template representation exposed by catalog endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    category: ItemCategory
    item_type: ItemType
    rarity: Rarity
    slot: Optional[EquipmentSlot] = None
    rank_requirement: HunterRank
    level_requirement: int
    base_power_bonus: int
    weight: float
    max_durability: int
    max_stack: int
    icon: str
    base_stats: Dict[str, Any] = Field(default_factory=dict)
    stat_modifiers: Dict[str, Any] = Field(default_factory=dict)
    properties: Dict[str, Any] = Field(default_factory=dict)
    tags: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ItemCatalogListResponse(BaseModel):
    """Paginated list of catalog item templates."""

    items: List[ItemTemplateResponse]
    pagination: PaginationMeta
