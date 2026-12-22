"""Title system database models for titles, passive stat boosts, and active status."""

import uuid
from datetime import datetime, timezone
from typing import Dict

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class TitleModel(Base):
    """Catalog defining hunter titles and passive attribute modifiers."""

    __tablename__ = "title_catalog"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    unlock_condition: Mapped[Dict] = mapped_column(JSON, default=dict, nullable=False)
    passive_stat_bonuses: Mapped[Dict] = mapped_column(JSON, default=dict, nullable=False)


class HunterTitleAssociation(Base):
    """Association table managing unlocked titles and currently equipped title."""

    __tablename__ = "hunter_titles"
    __table_args__ = (
        UniqueConstraint("user_id", "title_id", name="uq_hunter_titles_user_title"),
        Index("ix_hunter_titles_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("title_catalog.id", ondelete="CASCADE"), nullable=False
    )

    is_unlocked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    title: Mapped["TitleModel"] = relationship("TitleModel")
