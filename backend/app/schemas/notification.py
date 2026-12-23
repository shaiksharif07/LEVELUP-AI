"""Pydantic v2 DTO schemas for Notifications (Sprint 7 Module 5)."""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict

from app.schemas.common import PaginationMeta


class NotificationSchema(BaseModel):
    """Public-safe notification DTO omitting internal source keys unless needed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    message: str
    category: str
    event_type: Optional[str] = None
    actor_id: Optional[uuid.UUID] = None
    payload: Optional[Dict[str, Any]] = None
    is_read: bool
    read_at: Optional[datetime] = None
    is_archived: bool
    archived_at: Optional[datetime] = None
    created_at: datetime


class NotificationListResponse(BaseModel):
    items: List[NotificationSchema]
    pagination: PaginationMeta


class UnreadCountResponse(BaseModel):
    unread_count: int


class MarkAllReadResponse(BaseModel):
    updated_count: int
