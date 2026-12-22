"""Achievement system database models for tracking player accomplishments and hidden achievements."""

import uuid
from datetime import datetime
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
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class AchievementCategory(str, Enum):
    LEVEL = "level"
    DUNGEON = "dungeon"
    QUEST = "quest"
    EQUIPMENT = "equipment"
    SPECIAL = "special"


class AchievementModel(Base):
    """Catalog model defining achievement criteria and rewards."""

    __tablename__ = "achievement_catalog"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[AchievementCategory] = mapped_column(
        SQLEnum(AchievementCategory), default=AchievementCategory.SPECIAL, nullable=False
    )
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    target_threshold: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    gold_reward: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    xp_reward: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    title_reward: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)


class HunterAchievementProgress(Base):
    """Association tracking hunter progression towards specific achievements."""

    __tablename__ = "hunter_achievement_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "achievement_id", name="uq_hunter_ach_progress_user_ach"),
        CheckConstraint("current_progress >= 0", name="ck_hunter_ach_progress_nonneg"),
        Index("ix_hunter_ach_progress_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    achievement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("achievement_catalog.id", ondelete="CASCADE"), nullable=False
    )

    current_progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    achievement: Mapped["AchievementModel"] = relationship("AchievementModel")
