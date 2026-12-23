"""Persistent Activity Feed model for social, guild, and progression milestones (Sprint 7 Module 5)."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class NotificationCategory(str, Enum):
    SYSTEM = "SYSTEM"
    SOCIAL = "SOCIAL"
    GUILD = "GUILD"
    PROGRESSION = "PROGRESSION"
    DUNGEON = "DUNGEON"


class ActivityCategory(str, Enum):
    SOCIAL = "SOCIAL"
    GUILD = "GUILD"
    PROGRESSION = "PROGRESSION"


class ActivityEvent(Base):
    """Idempotent player activity milestone record respecting privacy and block policies."""

    __tablename__ = "activity_events"
    __table_args__ = (
        CheckConstraint(
            "category IN ('SOCIAL', 'GUILD', 'PROGRESSION')",
            name="ck_activity_category_valid",
        ),
        CheckConstraint(
            "visibility IN ('PUBLIC', 'FRIENDS_ONLY', 'PRIVATE')",
            name="ck_activity_visibility_valid",
        ),
        UniqueConstraint(
            "event_type",
            "source_event_id",
            name="uq_activity_event_source",
        ),
        Index("ix_activity_events_actor_created", "actor_id", "created_at"),
        Index("ix_activity_events_guild_created", "guild_id", "created_at"),
        Index("ix_activity_events_vis_created", "visibility", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    guild_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("guilds.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    visibility: Mapped[str] = mapped_column(
        String(20), default="PUBLIC", nullable=False, index=True
    )
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    payload: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    source_event_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False, index=True
    )
