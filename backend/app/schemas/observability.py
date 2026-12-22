"""Pydantic DTO schemas for administrative transactional outbox observability."""

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from app.models.outbox import OutboxStatus
from app.schemas.common import PaginationMeta


class OutboxSummaryResponse(BaseModel):
    """Aggregate operational counts for the transactional outbox (no PII or payloads)."""

    outbox_enabled: bool
    total: int
    pending: int
    processing: int
    published: int
    failed: int
    expired_leases: int
    retriable_pending: int


class OutboxEventSummarySchema(BaseModel):
    """Safe metadata projection of an outbox event (excludes raw payload and user_id)."""

    id: uuid.UUID
    event_type: str
    source: str
    status: OutboxStatus
    attempts: int
    max_attempts: int
    available_at: datetime
    locked_by: Optional[str] = None
    locked_at: Optional[datetime] = None
    lease_expires_at: Optional[datetime] = None
    last_error: Optional[str] = None
    created_at: datetime
    published_at: Optional[datetime] = None
    payload_keys: List[str]


class OutboxEventListResponse(BaseModel):
    """Paginated operational list of outbox event summaries."""

    items: List[OutboxEventSummarySchema]
    pagination: PaginationMeta
