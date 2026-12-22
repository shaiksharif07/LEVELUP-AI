"""Hunter Attributes and Progression database models."""

import uuid
from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Index, Integer, UniqueConstraint
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AttributeType(str, Enum):
    STRENGTH = "strength"
    AGILITY = "agility"
    VITALITY = "vitality"
    INTELLIGENCE = "intelligence"
    PERCEPTION = "perception"
    LUCK = "luck"


class HunterAttributeModel(Base):
    """Detailed attribute model storing base, bonus, gear, and buff values."""

    __tablename__ = "hunter_attribute_records"
    __table_args__ = (
        UniqueConstraint("user_id", "attribute_type", name="uq_hunter_attr_records_user_type"),
        Index("ix_hunter_attr_records_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    attribute_type: Mapped[AttributeType] = mapped_column(SQLEnum(AttributeType), nullable=False)

    base_value: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    bonus_value: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    equipment_bonus: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    buff_bonus: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    @property
    def final_value(self) -> int:
        return self.base_value + self.bonus_value + self.equipment_bonus + self.buff_bonus
