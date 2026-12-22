"""Equipment, Loadout, Item Templates, and Loot Table database models."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import (
    Enum as SQLEnum,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.item import ItemCategory
from app.models.user import HunterRank, ItemType


class EquipmentSlot(str, Enum):
    WEAPON_MAIN = "weapon_main"
    WEAPON_OFF = "weapon_off"
    HELMET = "helmet"
    CHEST = "chest"
    GLOVES = "gloves"
    LEGS = "legs"
    BOOTS = "boots"
    RING = "ring"
    NECKLACE = "necklace"
    ARTIFACT_SLOT_1 = "artifact_slot_1"
    ARTIFACT_SLOT_2 = "artifact_slot_2"


class Rarity(str, Enum):
    COMMON = "Common"
    UNCOMMON = "Uncommon"
    RARE = "Rare"
    EPIC = "Epic"
    LEGENDARY = "Legendary"
    MYTHIC = "Mythic"


class ConsumableEffectType(str, Enum):
    HEAL_HP = "heal_hp"
    RESTORE_MP = "restore_mp"
    XP_BOOST = "xp_boost"
    STREAK_PROTECTION = "streak_protection"
    STAT_BUFF = "stat_buff"


class ItemTemplate(Base):
    """Catalog of item prototypes, stats, slot requirements, and properties."""

    __tablename__ = "item_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[ItemCategory] = mapped_column(
        SQLEnum(ItemCategory), default=ItemCategory.WEAPON, nullable=False
    )
    item_type: Mapped[ItemType] = mapped_column(SQLEnum(ItemType), nullable=False)
    rarity: Mapped[Rarity] = mapped_column(SQLEnum(Rarity), default=Rarity.COMMON, nullable=False)
    slot: Mapped[Optional[EquipmentSlot]] = mapped_column(SQLEnum(EquipmentSlot), nullable=True)

    rank_requirement: Mapped[HunterRank] = mapped_column(
        SQLEnum(HunterRank), default=HunterRank.E, nullable=False
    )
    level_requirement: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    base_power_bonus: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    max_durability: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    max_stack: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    icon: Mapped[str] = mapped_column(String(100), default="box", nullable=False)

    base_stats: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    stat_modifiers: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    properties: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    tags: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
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


class Loadout(Base):
    """Named gear build configuration for a hunter profile."""

    __tablename__ = "loadouts"
    __table_args__ = (
        Index("ix_loadouts_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), default="Main Build", nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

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
    user: Mapped["User"] = relationship("User")  # type: ignore # noqa: F821
    equipment_slots: Mapped[List["Equipment"]] = relationship(
        "Equipment", back_populates="loadout", cascade="all, delete-orphan"
    )


class Equipment(Base):
    """Equipped item mapping referencing an InventoryItem instance per slot and loadout."""

    __tablename__ = "equipment"
    __table_args__ = (
        UniqueConstraint("user_id", "loadout_id", "slot", name="uq_equipment_user_loadout_slot"),
        Index("ix_equipment_user_id", "user_id"),
        Index("ix_equipment_loadout_id", "loadout_id"),
        Index("ix_equipment_inventory_item_id", "inventory_item_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    loadout_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("loadouts.id", ondelete="CASCADE"), nullable=True
    )
    slot: Mapped[EquipmentSlot] = mapped_column(SQLEnum(EquipmentSlot), nullable=False)
    inventory_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_items.id", ondelete="SET NULL"), nullable=True
    )

    equipped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    loadout: Mapped[Optional["Loadout"]] = relationship("Loadout", back_populates="equipment_slots")
    inventory_item: Mapped[Optional["InventoryItem"]] = relationship("InventoryItem")  # type: ignore # noqa: F821


class LootTable(Base):
    """Loot distribution tables associated with dungeons or quest tiers."""

    __tablename__ = "loot_tables"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    rank_requirement: Mapped[HunterRank] = mapped_column(
        SQLEnum(HunterRank), default=HunterRank.E, nullable=False
    )

    # Relationships
    drop_rules: Mapped[List["LootDropRule"]] = relationship(
        "LootDropRule", back_populates="loot_table", cascade="all, delete-orphan"
    )


class LootDropRule(Base):
    """Specific item drop rules and probabilities inside a loot table."""

    __tablename__ = "loot_drop_rules"
    __table_args__ = (
        CheckConstraint("drop_chance >= 0.0 AND drop_chance <= 1.0", name="ck_loot_drop_chance_range"),
        CheckConstraint("min_quantity >= 1", name="ck_loot_min_qty_positive"),
        CheckConstraint("max_quantity >= min_quantity", name="ck_loot_max_qty_gte_min"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    loot_table_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("loot_tables.id", ondelete="CASCADE"), nullable=False
    )
    item_template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("item_templates.id", ondelete="CASCADE"), nullable=False
    )
    drop_chance: Mapped[float] = mapped_column(Float, nullable=False)  # 0.0 to 1.0
    min_quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Relationships
    loot_table: Mapped["LootTable"] = relationship("LootTable", back_populates="drop_rules")
    item_template: Mapped["ItemTemplate"] = relationship("ItemTemplate")


class LootClaim(Base):
    """Dedicated idempotency ledger preventing duplicate loot claims across concurrent requests."""

    __tablename__ = "loot_claims"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_loot_claims_user_idempotency"),
        Index("ix_loot_claims_user_id", "user_id"),
        Index("ix_loot_claims_loot_table_id", "loot_table_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    loot_table_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("loot_tables.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    source: Mapped[str] = mapped_column(String(60), default="dungeon_clear", nullable=False)
    claimed_item_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    claimed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
