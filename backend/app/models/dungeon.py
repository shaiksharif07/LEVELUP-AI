import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.user import HunterRank

if TYPE_CHECKING:
    from app.models.user import User


class DungeonInstanceStatus(str, Enum):
    OPEN = "OPEN"
    RAIDING = "RAIDING"
    CLEARED = "CLEARED"
    EXPIRED = "EXPIRED"


class DungeonRaidStatus(str, Enum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REWARDED = "REWARDED"


class DungeonTemplate(Base):
    __tablename__ = "dungeon_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, nullable=False
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    rank_requirement: Mapped[HunterRank] = mapped_column(
        SQLEnum(HunterRank), nullable=False
    )
    time_limit_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    base_xp: Mapped[int] = mapped_column(Integer, nullable=False)
    base_gold: Mapped[int] = mapped_column(Integer, nullable=False)
    boss_name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    instances: Mapped[list["DungeonInstance"]] = relationship(
        "DungeonInstance", back_populates="template", cascade="all, delete-orphan"
    )


class DungeonInstance(Base):
    __tablename__ = "dungeon_instances"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("dungeon_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[DungeonInstanceStatus] = mapped_column(
        SQLEnum(DungeonInstanceStatus), default=DungeonInstanceStatus.OPEN, nullable=False
    )
    difficulty_modifier: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    template: Mapped[DungeonTemplate] = relationship(
        "DungeonTemplate", back_populates="instances"
    )
    raids: Mapped[list["DungeonRaid"]] = relationship(
        "DungeonRaid", back_populates="instance", cascade="all, delete-orphan"
    )


class DungeonRaid(Base):
    __tablename__ = "dungeon_raids"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    hunter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    instance_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dungeon_instances.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[DungeonRaidStatus] = mapped_column(
        SQLEnum(DungeonRaidStatus), default=DungeonRaidStatus.ACTIVE, nullable=False
    )
    
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    reward_context: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Relationships
    instance: Mapped[DungeonInstance] = relationship("DungeonInstance", back_populates="raids")
    user: Mapped["User"] = relationship("User")

    __table_args__ = (
        Index(
            "idx_active_raid_per_hunter",
            "hunter_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )
