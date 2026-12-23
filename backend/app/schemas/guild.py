"""Pydantic v2 DTO schemas for Guilds, Memberships, and Invitations (Sprint 7 Module 4)."""

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.social import GuildInvitationStatus, GuildRole, GuildVisibility
from app.schemas.common import PaginationMeta


class CreateGuildRequest(BaseModel):
    name: str = Field(..., min_length=3, max_length=80)
    tag: str = Field(..., min_length=2, max_length=10, pattern=r"^[A-Za-z0-9_-]+$")
    description: Optional[str] = Field(None, max_length=500)
    visibility: GuildVisibility = GuildVisibility.PUBLIC
    max_members: int = Field(50, ge=2, le=200)


class UpdateGuildRequest(BaseModel):
    description: Optional[str] = Field(None, max_length=500)
    visibility: Optional[GuildVisibility] = None
    max_members: Optional[int] = Field(None, ge=2, le=200)


class GuildSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    tag: str
    description: Optional[str] = None
    visibility: GuildVisibility
    leader_id: Optional[uuid.UUID] = None
    max_members: int
    member_count: int = 0
    is_disbanded: bool = False
    disbanded_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class GuildListResponse(BaseModel):
    items: List[GuildSchema]
    pagination: PaginationMeta


class GuildMemberSchema(BaseModel):
    id: uuid.UUID
    guild_id: uuid.UUID
    user_id: uuid.UUID
    username: str
    role: GuildRole
    level: Optional[int] = None
    rank: Optional[str] = None
    joined_at: datetime


class GuildMemberListResponse(BaseModel):
    items: List[GuildMemberSchema]
    pagination: PaginationMeta


class AssignGuildRoleRequest(BaseModel):
    role: GuildRole


class TransferLeadershipRequest(BaseModel):
    new_leader_id: uuid.UUID


class CreateGuildInvitationRequest(BaseModel):
    invitee_id: uuid.UUID
    message: Optional[str] = Field(None, max_length=255)
    idempotency_key: Optional[str] = Field(None, min_length=1, max_length=128)


class GuildInvitationSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    guild_id: uuid.UUID
    guild_name: Optional[str] = None
    inviter_id: Optional[uuid.UUID] = None
    invitee_id: uuid.UUID
    status: GuildInvitationStatus
    message: Optional[str] = None
    expires_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    created_at: datetime


class GuildInvitationListResponse(BaseModel):
    items: List[GuildInvitationSchema]
    pagination: PaginationMeta
