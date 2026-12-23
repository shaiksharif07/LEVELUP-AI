"""Inventory Container, Item Affixes, and Audit Trail database models."""

import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.item import ContainerType, ContainerVisibility


class InventoryContainer(Base):
    """Multi-container infrastructure (Player Inventory, Vault, Guild Storage, Mailbox, etc.)."""

    __tablename__ = "inventory_containers"
    __table_args__ = (
        CheckConstraint("slot_capacity >= 1", name="ck_container_slot_capacity_pos"),
        CheckConstraint("current_weight >= 0.0", name="ck_container_current_weight_nonneg"),
        CheckConstraint("max_weight > 0.0", name="ck_container_max_weight_pos"),
        Index("ix_inventory_containers_owner_id", "owner_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    container_type: Mapped[ContainerType] = mapped_column(
        SQLEnum(ContainerType), default=ContainerType.PLAYER_INVENTORY, nullable=False
    )
    visibility: Mapped[ContainerVisibility] = mapped_column(
        SQLEnum(ContainerVisibility), default=ContainerVisibility.PRIVATE, nullable=False
    )

    name: Mapped[str] = mapped_column(String(100), default="Main Inventory", nullable=False)
    slot_capacity: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    weight_capacity: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    current_weight: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_weight: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    item_capacity: Mapped[int] = mapped_column(Integer, default=50, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    owner: Mapped["User"] = relationship("User")  # type: ignore # noqa: F821
    items: Mapped[List["InventoryItem"]] = relationship("InventoryItem", back_populates="container")  # type: ignore # noqa: F821


class ItemAffix(Base):
    """Dynamic procedural stat modifiers and magical properties attached to an InventoryItem."""

    __tablename__ = "item_affixes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    inventory_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False
    )
    affix_type: Mapped[str] = mapped_column(String(50), nullable=False)  # e.g., STRENGTH_BOOST, CRITICAL_CHANCE
    stat_name: Mapped[str] = mapped_column(String(50), nullable=False)   # e.g., strength, critical_chance
    value: Mapped[float] = mapped_column(Float, nullable=False)
    rolled_value: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    min_value: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_value: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tier: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="random_roll", nullable=False)
    is_percentage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    inventory_item: Mapped["InventoryItem"] = relationship("InventoryItem", back_populates="affixes")  # type: ignore # noqa: F821


# =====================================================================
# FUTURE EXPANSION PLACEHOLDER MODELS
# =====================================================================

class ItemEnchantment(Base):
    """Placeholder table for future item enchantments."""

    __tablename__ = "item_enchantments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    inventory_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False
    )
    enchant_type: Mapped[str] = mapped_column(String(50), nullable=False)
    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class ItemGem(Base):
    """Placeholder table for future gem socketing."""

    __tablename__ = "item_gems"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    inventory_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False
    )
    socket_index: Mapped[int] = mapped_column(Integer, nullable=False)
    gem_template_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class RepairHistory(Base):
    """Placeholder audit table for item durability repairs."""

    __tablename__ = "repair_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    inventory_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_items.id", ondelete="SET NULL"), nullable=True
    )
    repaired_durability: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_gold: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    repaired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class TradeHistory(Base):
    """Placeholder audit table for player-to-player trade events."""

    __tablename__ = "trade_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    sender_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    receiver_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    inventory_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_items.id", ondelete="SET NULL"), nullable=True
    )
    traded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
