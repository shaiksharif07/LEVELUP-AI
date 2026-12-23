"""Pydantic v2 DTO schemas for centralized economy and gold ledger endpoints."""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.economy import GoldTransactionType
from app.schemas.common import PaginationMeta


class GoldBalanceResponse(BaseModel):
    """Current authoritative gold balance for the authenticated hunter."""

    user_id: uuid.UUID
    gold: int


class GoldLedgerEntrySchema(BaseModel):
    """Serialized immutable gold ledger entry."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    transaction_type: GoldTransactionType
    amount: int
    balance_before: int
    balance_after: int
    reason: str
    reference_type: Optional[str] = None
    reference_id: Optional[str] = None
    counterparty_user_id: Optional[uuid.UUID] = None
    idempotency_key: Optional[str] = None
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class GoldLedgerListResponse(BaseModel):
    """Paginated gold ledger history response."""

    items: List[GoldLedgerEntrySchema]
    pagination: PaginationMeta


class AdminGoldAdjustmentRequest(BaseModel):
    """Strict ADMIN-only compensating gold adjustment request."""

    model_config = ConfigDict(extra="forbid")

    target_user_id: uuid.UUID
    amount: int = Field(..., gt=0, le=1_000_000_000)
    direction: Literal["credit", "debit"]
    reason: str = Field(..., min_length=3, max_length=100)
    idempotency_key: Optional[str] = Field(None, min_length=1, max_length=128)
