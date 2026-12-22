"""Pydantic v2 DTO schemas for Loot rolling, claiming, and history."""

import uuid
from datetime import datetime
from typing import Any, Dict, List

from pydantic import BaseModel, ConfigDict, Field

from app.models.equipment import Rarity
from app.models.user import HunterRank, ItemType
from app.schemas.common import PaginationMeta


class LootRollRequest(BaseModel):
    """Server-authoritative loot roll request (client cannot specify rewards or odds)."""

    model_config = ConfigDict(extra="forbid")

    loot_table_id: uuid.UUID
    source: str = Field(default="dungeon_clear", min_length=1, max_length=60)


class LootClaimRequest(BaseModel):
    """Idempotent loot claim request referencing a server-side loot table."""

    model_config = ConfigDict(extra="forbid")

    loot_table_id: uuid.UUID
    idempotency_key: str = Field(..., min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_\-:.]+$")
    source: str = Field(default="dungeon_clear", min_length=1, max_length=60)


class LootRolledItemSchema(BaseModel):
    """Single item dropped or previewed from a server-side loot table roll."""

    item_template_id: uuid.UUID
    name: str
    item_type: ItemType
    rarity: Rarity
    quantity: int = Field(ge=1)
    affixes: List[Dict[str, Any]] = Field(default_factory=list)


class LootRollResponse(BaseModel):
    """Response for a server-side loot roll preview."""

    hunter_id: uuid.UUID
    loot_table_id: uuid.UUID
    loot_table_name: str
    required_rank: HunterRank
    source: str
    rolled_items: List[LootRolledItemSchema]
    rolled_at: datetime


class LootClaimResponse(BaseModel):
    """Response for an atomic, idempotent loot claim."""

    hunter_id: uuid.UUID
    loot_table_id: uuid.UUID
    idempotency_key: str
    source: str
    claimed_items: List[LootRolledItemSchema]
    claimed_item_ids: List[uuid.UUID]
    claimed_at: datetime


class LootHistoryEntrySchema(BaseModel):
    """Historical record of an item acquired via loot."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    item_name: str
    item_type: ItemType
    rarity: str
    quantity: int
    power_bonus: int
    acquired_source: str
    acquired_at: datetime
    tags: Dict[str, Any] = Field(default_factory=dict)


class LootHistoryResponse(BaseModel):
    """Paginated list of loot acquisition history entries."""

    items: List[LootHistoryEntrySchema]
    pagination: PaginationMeta
