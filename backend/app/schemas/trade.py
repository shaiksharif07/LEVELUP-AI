"""Pydantic v2 DTO schemas for atomic player-to-player trading (Sprint 7 Module 1)."""

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.trade import TradeStatus
from app.schemas.common import PaginationMeta


class CreateTradeRequest(BaseModel):
    """Strict request DTO for initiating a trade offer (initiator_id comes from JWT)."""

    model_config = ConfigDict(extra="forbid")

    counterparty_id: uuid.UUID
    initiator_item_ids: List[uuid.UUID] = Field(default_factory=list, max_length=50)
    counterparty_item_ids: List[uuid.UUID] = Field(default_factory=list, max_length=50)
    initiator_gold: int = Field(0, ge=0, le=1_000_000_000)
    counterparty_gold: int = Field(0, ge=0, le=1_000_000_000)
    idempotency_key: Optional[str] = Field(None, min_length=1, max_length=128)
    message: Optional[str] = Field(None, max_length=255)


class TradeResponseSchema(BaseModel):
    """Serialized player-to-player trade offer."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    initiator_id: uuid.UUID
    counterparty_id: uuid.UUID
    initiator_gold: int
    counterparty_gold: int
    initiator_item_ids: List[str]
    counterparty_item_ids: List[str]
    status: TradeStatus
    idempotency_key: Optional[str] = None
    message: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    resolved_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class TradeListResponse(BaseModel):
    """Paginated list of trade offers."""

    items: List[TradeResponseSchema]
    pagination: PaginationMeta
