import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING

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
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.user import User


class QuestFrequency(str, Enum):
    NONE = "none"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class QuestDomain(str, Enum):
    FITNESS = "fitness"
    STUDY = "study"
    READING = "reading"
    HEALTH = "health"
    SLEEP = "sleep"
    FINANCE = "finance"
    CUSTOM = "custom"


class QuestClassification(str, Enum):
    MAIN = "main"
    SIDE = "side"
    HIDDEN = "hidden"
    BOSS = "boss"
    EVENT = "event"


class QuestDifficulty(str, Enum):
    EASY = "easy"
    NORMAL = "normal"
    HARD = "hard"
    ELITE = "elite"
    LEGENDARY = "legendary"


class QuestStatus(str, Enum):
    AVAILABLE = "available"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    VERIFIED = "verified"
    REWARDED = "rewarded"
    ARCHIVED = "archived"
    FAILED = "failed"
    EXPIRED = "expired"


class ObjectiveType(str, Enum):
    KILL_ENEMY = "kill_enemy"
    DEFEAT_BOSS = "defeat_boss"
    COMPLETE_DUNGEON = "complete_dungeon"
    COLLECT_ITEM = "collect_item"
    REACH_LEVEL = "reach_level"
    ACQUIRE_EQUIPMENT = "acquire_equipment"
    COMPLETE_QUEST = "complete_quest"
    GUILD_ACTIVITY = "guild_activity"


class QuestSource(str, Enum):
    SYSTEM = "system"
    AI = "ai"
    TEMPLATE = "template"
    USER = "user"
    EVENT = "event"
    ADMIN = "admin"


class RewardType(str, Enum):
    XP = "xp"
    GOLD = "gold"
    STAT_POINTS = "stat_points"
    ITEM = "item"
    TITLE = "title"
    ARTIFACT = "artifact"


class QuestTemplate(Base):
    __tablename__ = "quest_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, nullable=False
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)

    frequency: Mapped[QuestFrequency] = mapped_column(
        SQLEnum(QuestFrequency), nullable=False
    )
    domain: Mapped[QuestDomain] = mapped_column(SQLEnum(QuestDomain), nullable=False)
    classification: Mapped[QuestClassification] = mapped_column(
        SQLEnum(QuestClassification), nullable=False
    )
    difficulty: Mapped[QuestDifficulty] = mapped_column(
        SQLEnum(QuestDifficulty), nullable=False
    )

    difficulty_score: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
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
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Relationships
    quests: Mapped[list["Quest"]] = relationship("Quest", back_populates="template")


class Quest(Base):
    __tablename__ = "quests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("quest_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, nullable=False
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)

    frequency: Mapped[QuestFrequency] = mapped_column(
        SQLEnum(QuestFrequency), nullable=False
    )
    domain: Mapped[QuestDomain] = mapped_column(SQLEnum(QuestDomain), nullable=False)
    classification: Mapped[QuestClassification] = mapped_column(
        SQLEnum(QuestClassification), nullable=False
    )
    difficulty: Mapped[QuestDifficulty] = mapped_column(
        SQLEnum(QuestDifficulty), nullable=False
    )
    difficulty_score: Mapped[int] = mapped_column(Integer, default=50, nullable=False)

    quest_source: Mapped[QuestSource] = mapped_column(
        SQLEnum(QuestSource), nullable=False
    )
    prerequisite_quest_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("quests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    chain_id: Mapped[str | None] = mapped_column(
        String(80), nullable=True, index=True
    )
    chain_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_repeatable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    repeat_cooldown_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    generated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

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
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_by: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Relationships
    template: Mapped[QuestTemplate | None] = relationship(
        "QuestTemplate", back_populates="quests"
    )
    conditions: Mapped[list["QuestCondition"]] = relationship(
        "QuestCondition", back_populates="quest", cascade="all, delete-orphan"
    )
    rewards: Mapped[list["QuestReward"]] = relationship(
        "QuestReward", back_populates="quest", cascade="all, delete-orphan"
    )
    hunter_quests: Mapped[list["HunterQuest"]] = relationship(
        "HunterQuest", back_populates="quest", cascade="all, delete-orphan"
    )
    histories: Mapped[list["QuestHistory"]] = relationship(
        "QuestHistory", back_populates="quest", cascade="all, delete-orphan"
    )


class QuestCondition(Base):
    __tablename__ = "quest_conditions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    quest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("quests.id", ondelete="CASCADE"), nullable=False
    )
    condition_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # e.g., "activity_count"
    objective_type: Mapped[str | None] = mapped_column(
        String(50), nullable=True, index=True
    )
    metric: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # e.g., "pushups", "study_minutes"
    operator: Mapped[str] = mapped_column(String(10), nullable=False)  # e.g., ">="
    target_value: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(
        String(30), nullable=False
    )  # e.g., "reps", "minutes"
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Relationships
    quest: Mapped[Quest] = relationship("Quest", back_populates="conditions")


class QuestReward(Base):
    __tablename__ = "quest_rewards"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    quest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("quests.id", ondelete="CASCADE"), nullable=False
    )
    reward_type: Mapped[RewardType] = mapped_column(SQLEnum(RewardType), nullable=False)
    value: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Relationships
    quest: Mapped[Quest] = relationship("Quest", back_populates="rewards")


class HunterQuest(Base):
    __tablename__ = "hunter_quests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    hunter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    quest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("quests.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[QuestStatus] = mapped_column(
        SQLEnum(QuestStatus), default=QuestStatus.ACCEPTED, nullable=False
    )

    current_progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    target_progress: Mapped[int] = mapped_column(Integer, nullable=False)
    completion_percentage: Mapped[float] = mapped_column(
        Float, default=0.0, nullable=False
    )

    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    repeat_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Relationships
    quest: Mapped[Quest] = relationship("Quest", back_populates="hunter_quests")
    user: Mapped["User"] = relationship("User")
    objectives: Mapped[list["HunterQuestObjective"]] = relationship(
        "HunterQuestObjective",
        back_populates="hunter_quest",
        cascade="all, delete-orphan",
    )


class QuestHistory(Base):
    __tablename__ = "quest_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    hunter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    quest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("quests.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[QuestStatus] = mapped_column(SQLEnum(QuestStatus), nullable=False)

    xp_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gold_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_time_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reward_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    quest: Mapped[Quest] = relationship("Quest", back_populates="histories")
    user: Mapped["User"] = relationship("User")


class HunterQuestObjective(Base):
    """Per-objective server-authoritative progress tracking for a HunterQuest."""

    __tablename__ = "hunter_quest_objectives"
    __table_args__ = (
        CheckConstraint("current_value >= 0", name="ck_hq_obj_current_nonneg"),
        CheckConstraint("target_value > 0", name="ck_hq_obj_target_pos"),
        UniqueConstraint(
            "hunter_quest_id",
            "condition_id",
            name="uq_hq_objective_condition",
        ),
        Index("ix_hq_obj_hq_completed", "hunter_quest_id", "is_completed"),
        Index("ix_hq_obj_type_completed", "objective_type", "is_completed"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    hunter_quest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("hunter_quests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    condition_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("quest_conditions.id", ondelete="SET NULL"),
        nullable=True,
    )
    objective_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    target_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True)
    current_value: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    target_value: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    hunter_quest: Mapped[HunterQuest] = relationship(
        "HunterQuest", back_populates="objectives"
    )


class QuestEventReceipt(Base):
    """Idempotency ledger preventing duplicate domain events from advancing quest objectives twice."""

    __tablename__ = "quest_event_receipts"
    __table_args__ = (
        UniqueConstraint(
            "hunter_id",
            "event_type",
            "source_event_id",
            name="uq_quest_event_receipt",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    hunter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class QuestClaim(Base):
    """DB-enforced unique claim record guaranteeing atomic, single-payout quest rewards."""

    __tablename__ = "quest_claims"
    __table_args__ = (
        UniqueConstraint("hunter_quest_id", name="uq_quest_claim_hq"),
        Index("ix_quest_claims_hunter_quest", "hunter_id", "quest_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    hunter_quest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("hunter_quests.id", ondelete="CASCADE"),
        nullable=False,
    )
    hunter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("quests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    xp_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gold_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reward_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    claimed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
