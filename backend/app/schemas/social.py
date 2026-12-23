"""Pydantic v2 DTO schemas for player discovery, friendships, and blocking (Sprint 7 Module 4)."""

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.social import FriendRequestStatus, ProfileVisibility
from app.schemas.common import PaginationMeta


class PublicPlayerProfileSchema(BaseModel):
    """Publicly safe player profile DTO — never exposes email, hashes, or security fields."""

    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    username: str
    profile_visibility: ProfileVisibility
    bio: Optional[str] = None
    level: Optional[int] = None
    rank: Optional[str] = None
    class_type: Optional[str] = None
    title: Optional[str] = None
    guild: Optional[str] = None
    power_score: Optional[int] = None
    status: Optional[str] = None
    streak: Optional[int] = None
    is_restricted: bool = False
    created_at: datetime


class PlayerListResponse(BaseModel):
    items: List[PublicPlayerProfileSchema]
    pagination: PaginationMeta


class PrivacySettingsSchema(BaseModel):
    profile_visibility: ProfileVisibility
    bio: Optional[str] = None


class UpdatePrivacyRequest(BaseModel):
    profile_visibility: Optional[ProfileVisibility] = None
    bio: Optional[str] = Field(None, max_length=280)


class SendFriendRequestDTO(BaseModel):
    recipient_id: uuid.UUID
    message: Optional[str] = Field(None, max_length=255)
    idempotency_key: Optional[str] = Field(None, min_length=1, max_length=128)


class FriendRequestSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sender_id: uuid.UUID
    recipient_id: uuid.UUID
    sender_username: Optional[str] = None
    recipient_username: Optional[str] = None
    status: FriendRequestStatus
    message: Optional[str] = None
    created_at: datetime
    resolved_at: Optional[datetime] = None


class FriendRequestListResponse(BaseModel):
    items: List[FriendRequestSchema]
    pagination: PaginationMeta


class FriendshipSchema(BaseModel):
    friendship_id: uuid.UUID
    friend_id: uuid.UUID
    username: str
    level: Optional[int] = None
    rank: Optional[str] = None
    class_type: Optional[str] = None
    guild: Optional[str] = None
    title: Optional[str] = None
    friends_since: datetime


class FriendListResponse(BaseModel):
    items: List[FriendshipSchema]
    pagination: PaginationMeta


class BlockPlayerRequest(BaseModel):
    blocked_id: uuid.UUID
    reason: Optional[str] = Field(None, max_length=255)


class PlayerBlockSchema(BaseModel):
    id: uuid.UUID
    blocker_id: uuid.UUID
    blocked_id: uuid.UUID
    blocked_username: Optional[str] = None
    reason: Optional[str] = None
    created_at: datetime


class BlockListResponse(BaseModel):
    items: List[PlayerBlockSchema]
    pagination: PaginationMeta
