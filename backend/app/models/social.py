"""Social system models: Friendships, Blocking, and Guilds (Sprint 7 Module 4)."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ProfileVisibility(str, Enum):
    PUBLIC = "PUBLIC"
    FRIENDS_ONLY = "FRIENDS_ONLY"
    PRIVATE = "PRIVATE"


class FriendRequestStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class GuildRole(str, Enum):
    LEADER = "LEADER"
    OFFICER = "OFFICER"
    MEMBER = "MEMBER"


class GuildVisibility(str, Enum):
    PUBLIC = "PUBLIC"
    INVITE_ONLY = "INVITE_ONLY"
    PRIVATE = "PRIVATE"


class GuildInvitationStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class FriendRequest(Base):
    """Directional friend request with atomic state transitions and idempotency."""

    __tablename__ = "friend_requests"
    __table_args__ = (
        CheckConstraint("sender_id <> recipient_id", name="ck_friend_req_no_self"),
        UniqueConstraint(
            "sender_id",
            "idempotency_key",
            name="uq_friend_req_sender_idem",
        ),
        Index(
            "ix_friend_req_pending_pair",
            "sender_id",
            "recipient_id",
            unique=True,
            sqlite_where=text("status = 'PENDING'"),
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index("ix_friend_req_recipient_status", "recipient_id", "status"),
        Index("ix_friend_req_sender_status", "sender_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    sender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[FriendRequestStatus] = mapped_column(
        SQLEnum(FriendRequestStatus, name="friendrequeststatus"),
        default=FriendRequestStatus.PENDING,
        nullable=False,
        index=True,
    )
    message: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Friendship(Base):
    """Canonical undirected friendship row with deterministic user pair ordering."""

    __tablename__ = "friendships"
    __table_args__ = (
        CheckConstraint(
            "user_low_id < user_high_id", name="ck_friendship_canonical_order"
        ),
        UniqueConstraint("user_low_id", "user_high_id", name="uq_friendship_pair"),
        Index("ix_friendships_low_created", "user_low_id", "created_at"),
        Index("ix_friendships_high_created", "user_high_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_low_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_high_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class PlayerBlock(Base):
    """Directional player block record enforced server-side across social & guild flows."""

    __tablename__ = "player_blocks"
    __table_args__ = (
        CheckConstraint("blocker_id <> blocked_id", name="ck_player_block_no_self"),
        UniqueConstraint("blocker_id", "blocked_id", name="uq_player_block_pair"),
        Index("ix_player_blocks_blocked_id", "blocked_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    blocker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    blocked_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class Guild(Base):
    """Player guild entity with soft disbanding to preserve audit/history references."""

    __tablename__ = "guilds"
    __table_args__ = (
        CheckConstraint(
            "max_members >= 2 AND max_members <= 200",
            name="ck_guild_max_members_range",
        ),
        Index("ix_guilds_visibility_disbanded", "visibility", "is_disbanded"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(
        String(80), unique=True, index=True, nullable=False
    )
    tag: Mapped[str] = mapped_column(
        String(10), unique=True, index=True, nullable=False
    )
    description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    visibility: Mapped[GuildVisibility] = mapped_column(
        SQLEnum(GuildVisibility, name="guildvisibility"),
        default=GuildVisibility.PUBLIC,
        nullable=False,
        index=True,
    )
    leader_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    max_members: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    is_disbanded: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )
    disbanded_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )


class GuildMembership(Base):
    """Active guild membership; partial unique index enforces at most one LEADER per guild."""

    __tablename__ = "guild_memberships"
    __table_args__ = (
        UniqueConstraint("guild_id", "user_id", name="uq_guild_membership_pair"),
        Index(
            "uq_guild_single_leader",
            "guild_id",
            unique=True,
            sqlite_where=text("role = 'LEADER'"),
            postgresql_where=text("role = 'LEADER'"),
        ),
        Index("ix_guild_memberships_guild_role", "guild_id", "role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    guild_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("guilds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[GuildRole] = mapped_column(
        SQLEnum(GuildRole, name="guildrole"),
        default=GuildRole.MEMBER,
        nullable=False,
        index=True,
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )


class GuildInvitation(Base):
    """Expirable guild invitation with atomic CAS state transitions."""

    __tablename__ = "guild_invitations"
    __table_args__ = (
        UniqueConstraint(
            "inviter_id",
            "idempotency_key",
            name="uq_guild_invite_inviter_idem",
        ),
        Index(
            "ix_guild_invite_pending_pair",
            "guild_id",
            "invitee_id",
            unique=True,
            sqlite_where=text("status = 'PENDING'"),
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index("ix_guild_invites_invitee_status", "invitee_id", "status"),
        Index("ix_guild_invites_status_expires_at", "status", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    guild_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("guilds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    inviter_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    invitee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[GuildInvitationStatus] = mapped_column(
        SQLEnum(GuildInvitationStatus, name="guildinvitationstatus"),
        default=GuildInvitationStatus.PENDING,
        nullable=False,
        index=True,
    )
    message: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )
