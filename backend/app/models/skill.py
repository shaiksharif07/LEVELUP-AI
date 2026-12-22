"""Skill system database models for active/passive abilities and skill trees."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Dict

from sqlalchemy import (
    JSON,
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


class SkillType(str, Enum):
    ACTIVE = "active"
    PASSIVE = "passive"


class SkillCategory(str, Enum):
    COMBAT = "combat"
    BUFF = "buff"
    UTILITY = "utility"
    SPECIAL = "special"


class Skill(Base):
    """Catalog template defining a skill ability and scaling properties."""

    __tablename__ = "skills"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    skill_type: Mapped[SkillType] = mapped_column(SQLEnum(SkillType), nullable=False)
    category: Mapped[SkillCategory] = mapped_column(
        SQLEnum(SkillCategory), default=SkillCategory.COMBAT, nullable=False
    )

    mana_cost: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    required_level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_level: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    scaling: Mapped[Dict] = mapped_column(JSON, default=dict, nullable=False)


class HunterSkill(Base):
    """Association table storing hunter learned skills and current upgrade level."""

    __tablename__ = "hunter_skills"
    __table_args__ = (
        UniqueConstraint("user_id", "skill_id", name="uq_hunter_skills_user_skill"),
        CheckConstraint("current_level >= 1", name="ck_hunter_skills_level_pos"),
        Index("ix_hunter_skills_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    skill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False
    )
    current_level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_equipped: Mapped[bool] = mapped_column(default=False, nullable=False)
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    skill: Mapped["Skill"] = relationship("Skill")
