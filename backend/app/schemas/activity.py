"""Pydantic v2 DTO schemas for Activity Feed (Sprint 7 Module 5)."""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict

from app.schemas.common import PaginationMeta


class ActivityEventSchema(BaseModel):
    """Public-safe activity feed item DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: Optional[uuid.UUID] = None
    actor_username: Optional[str] = None
    guild_id: Optional[uuid.UUID] = None
    category: str
    event_type: str
    visibility: str
    summary: str
    payload: Optional[Dict[str, Any]] = None
    created_at: datetime


class ActivityFeedResponse(BaseModel):
    items: List[ActivityEventSchema]
    pagination: PaginationMeta
