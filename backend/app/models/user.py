import uuid
from datetime import date as python_date
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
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
from app.models.inventory import InventoryContainer
from app.models.item import BoundStatus, ItemCategory


class UserRole(str, Enum):
    PLAYER = "player"
    MODERATOR = "moderator"
    ADMIN = "admin"


class ItemType(str, Enum):
    WEAPON = "weapon"
    ARMOR = "armor"
    TITLE = "title"
    ARTIFACT = "artifact"
    CONSUMABLE = "consumable"
    KEY = "key"
    QUEST_ITEM = "quest_item"


class HunterClass(str, Enum):
    WARRIOR = "Warrior"
    MAGE = "Mage"
    ASSASSIN = "Assassin"
    TANK = "Tank"
    HEALER = "Healer"
    RANGER = "Ranger"


class HunterStatus(str, Enum):
    ACTIVE = "Active"
    INACTIVE = "Inactive"
    RETIRED = "Retired"


class HunterRank(str, Enum):
    E = "E"
    D = "D"
    C = "C"
    B = "B"
    A = "A"
    S = "S"
    NATIONAL = "National"
    MONARCH = "Monarch"


class AchievementConditionType(str, Enum):
    LEVEL = "level"
    ATTRIBUTE_MAX = "attribute_max"
    POWER_SCORE = "power_score"
    RANK = "rank"


class TimelineEventType(str, Enum):
    ACTIVITY_COMPLETED = "activity_completed"
    LEVEL_UP = "level_up"
    RANK_UP = "rank_up"
    ACHIEVEMENT_UNLOCKED = "achievement_unlocked"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SQLEnum(UserRole), default=UserRole.PLAYER, nullable=False
    )
    
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    profile: Mapped["Profile"] = relationship(
        "Profile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    sessions: Mapped[list["Session"]] = relationship(
        "Session", back_populates="user", cascade="all, delete-orphan"
    )
    login_histories: Mapped[list["LoginHistory"]] = relationship(
        "LoginHistory", back_populates="user", cascade="all, delete-orphan"
    )
    email_verification_tokens: Mapped[list["EmailVerificationToken"]] = relationship(
        "EmailVerificationToken", back_populates="user", cascade="all, delete-orphan"
    )
    password_reset_tokens: Mapped[list["PasswordResetToken"]] = relationship(
        "PasswordResetToken", back_populates="user", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="user", cascade="all, delete-orphan"
    )
    hunter_achievements: Mapped[list["HunterAchievement"]] = relationship(
        "HunterAchievement", back_populates="user", cascade="all, delete-orphan"
    )
    xp_histories: Mapped[list["XPHistory"]] = relationship(
        "XPHistory", back_populates="user", cascade="all, delete-orphan"
    )
    timeline_entries: Mapped[list["HunterTimeline"]] = relationship(
        "HunterTimeline", back_populates="user", cascade="all, delete-orphan"
    )
    inventory_items: Mapped[list["InventoryItem"]] = relationship(
        "InventoryItem", back_populates="user", cascade="all, delete-orphan"
    )
    containers: Mapped[list["InventoryContainer"]] = relationship(
        "InventoryContainer", back_populates="owner", cascade="all, delete-orphan"
    )
    daily_progresses: Mapped[list["DailyProgress"]] = relationship(
        "DailyProgress", back_populates="user", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        "Notification",
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="[Notification.user_id]",
    )


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint("level >= 1", name="ck_profile_level_pos"),
        CheckConstraint("xp >= 0", name="ck_profile_xp_nonneg"),
        CheckConstraint("gold >= 0", name="ck_profile_gold_nonneg"),
        CheckConstraint("stat_points >= 0", name="ck_profile_stat_points_nonneg"),
        CheckConstraint("skill_points >= 0", name="ck_profile_skill_points_nonneg"),
        CheckConstraint(
            "profile_visibility IN ('PUBLIC', 'FRIENDS_ONLY', 'PRIVATE')",
            name="ck_profile_visibility_valid",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    guild: Mapped[str] = mapped_column(String(100), default="None", nullable=False)
    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    xp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    power_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    class_type: Mapped[HunterClass] = mapped_column(
        SQLEnum(HunterClass), default=HunterClass.WARRIOR, nullable=False
    )
    title: Mapped[str] = mapped_column(String(100), default="None", nullable=False)
    status: Mapped[HunterStatus] = mapped_column(
        SQLEnum(HunterStatus), default=HunterStatus.ACTIVE, nullable=False
    )
    streak: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stat_points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skill_points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    gold: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    energy: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    max_energy: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    health: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    max_health: Mapped[int] = mapped_column(Integer, default=100, nullable=False)

    profile_visibility: Mapped[str] = mapped_column(
        String(20), default="PUBLIC", nullable=False, index=True
    )
    bio: Mapped[Optional[str]] = mapped_column(String(280), nullable=True)

    awakened_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="profile")
    attributes: Mapped[list["HunterAttribute"]] = relationship(
        "HunterAttribute", back_populates="profile", cascade="all, delete-orphan"
    )

    @property
    def rank(self) -> str:
        from app.engines.rank_engine import resolve_rank
        return resolve_rank(self.power_score).value


class HunterAttribute(Base):
    __tablename__ = "hunter_attributes"
    __table_args__ = (
        UniqueConstraint("profile_id", "name", name="uq_hunter_attr_profile_name"),
        Index("ix_hunter_attributes_profile_id", "profile_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.user_id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)  # strength, agility, vitality, intelligence, perception, discipline, knowledge, charisma
    current_value: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    growth_rate: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    source_of_increase: Mapped[str] = mapped_column(String(100), default="Awakening", nullable=False)

    # Relationships
    profile: Mapped["Profile"] = relationship("Profile", back_populates="attributes")


class XPHistory(Base):
    __tablename__ = "xp_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(100), nullable=False)  # Workout, Study, Daily Reset
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    multiplier: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="xp_histories")


class HunterTimeline(Base):
    __tablename__ = "hunter_timeline"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[TimelineEventType] = mapped_column(
        SQLEnum(TimelineEventType), nullable=False
    )
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    details: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="timeline_entries")


class Achievement(Base):
    __tablename__ = "achievements"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    condition_type: Mapped[AchievementConditionType] = mapped_column(
        SQLEnum(AchievementConditionType), nullable=False
    )
    condition_value: Mapped[str] = mapped_column(String(50), nullable=False)
    xp_reward: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    icon: Mapped[str] = mapped_column(String(50), default="star", nullable=False)

    # Relationships
    hunter_achievements: Mapped[list["HunterAchievement"]] = relationship(
        "HunterAchievement", back_populates="achievement", cascade="all, delete-orphan"
    )


class HunterAchievement(Base):
    __tablename__ = "hunter_achievements"
    __table_args__ = (
        UniqueConstraint("hunter_id", "achievement_id", name="uq_hunter_ach_hunter_ach"),
        Index("ix_hunter_achievements_hunter_id", "hunter_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    hunter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    achievement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("achievements.id", ondelete="CASCADE"), nullable=False
    )
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="hunter_achievements")
    achievement: Mapped["Achievement"] = relationship("Achievement", back_populates="hunter_achievements")


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_inventory_item_qty_nonneg"),
        CheckConstraint("weight >= 0.0", name="ck_inventory_item_weight_nonneg"),
        CheckConstraint("current_durability >= 0", name="ck_inventory_item_durability_nonneg"),
        CheckConstraint("max_durability >= 1", name="ck_inventory_item_max_durability_pos"),
        CheckConstraint("current_durability <= max_durability", name="ck_inventory_item_durability_lte_max"),
        Index("ix_inventory_items_user_id", "user_id"),
        Index("ix_inventory_items_container_id", "container_id"),
        Index("ix_inventory_items_template_id", "template_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    container_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_containers.id", ondelete="SET NULL"), nullable=True
    )
    template_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("item_templates.id", ondelete="SET NULL"), nullable=True
    )

    serial_number: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), default=uuid.uuid4, nullable=False
    )
    item_name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[ItemCategory] = mapped_column(
        SQLEnum(ItemCategory), default=ItemCategory.WEAPON, nullable=False
    )
    item_type: Mapped[ItemType] = mapped_column(SQLEnum(ItemType), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    rarity: Mapped[str] = mapped_column(String(50), default="Common", nullable=False)
    power_bonus: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    slot_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    position_x: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    position_y: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    current_durability: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    max_durability: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    max_stack_size: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_stackable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    enchant_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bound_status: Mapped[BoundStatus] = mapped_column(
        SQLEnum(BoundStatus), default=BoundStatus.UNBOUND, nullable=False
    )

    tradeable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    destroyable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    droppable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sellable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)
    last_owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True)

    is_equipped: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    acquired_source: Mapped[str] = mapped_column(String(100), default="Loot", nullable=False)

    tags: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    properties: Mapped[dict] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )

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
    user: Mapped["User"] = relationship("User", back_populates="inventory_items")
    container: Mapped[Optional["InventoryContainer"]] = relationship("InventoryContainer", back_populates="items")  # type: ignore # noqa: F821
    template: Mapped[Optional["ItemTemplate"]] = relationship("ItemTemplate")  # type: ignore # noqa: F821
    affixes: Mapped[list["ItemAffix"]] = relationship("ItemAffix", back_populates="inventory_item", cascade="all, delete-orphan")  # type: ignore # noqa: F821


class DailyProgress(Base):
    __tablename__ = "daily_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "date", name="uq_daily_progress_user_date"),
        Index("ix_daily_progress_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    date: Mapped[python_date] = mapped_column(
        Date, nullable=False
    )
    streak_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="daily_progresses")


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            "category IN ('SYSTEM', 'SOCIAL', 'GUILD', 'PROGRESSION', 'DUNGEON')",
            name="ck_notification_category_valid",
        ),
        UniqueConstraint(
            "user_id",
            "source_event_id",
            name="uq_notification_user_source_event",
        ),
        Index(
            "ix_notifications_user_read_archived_created",
            "user_id",
            "is_read",
            "is_archived",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    message: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(
        String(32), default="SYSTEM", nullable=False, index=True
    )
    event_type: Mapped[Optional[str]] = mapped_column(
        String(80), nullable=True, index=True
    )
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    payload: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    source_event_id: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True
    )
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    read_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship(
        "User", back_populates="notifications", foreign_keys=[user_id]
    )


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    device_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    browser: Mapped[str | None] = mapped_column(String(100), nullable=True)
    os: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    last_active: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="sessions")
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        "RefreshToken", back_populates="session", cascade="all, delete-orphan"
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    session: Mapped["Session"] = relationship("Session", back_populates="refresh_tokens")


class LoginHistory(Base):
    __tablename__ = "login_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    device: Mapped[str | None] = mapped_column(String(100), nullable=True)
    browser: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="login_histories")


class EmailVerificationToken(Base):
    __tablename__ = "email_verification_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="email_verification_tokens")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="password_reset_tokens")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_user_id", "user_id"),
        Index("ix_audit_logs_event_type", "event_type"),
        Index("ix_audit_logs_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    details: Mapped[str | None] = mapped_column(String(255), nullable=True)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="audit_logs")
