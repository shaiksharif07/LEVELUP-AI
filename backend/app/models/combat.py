"""Combat, Enemy Definition, Encounter, Status Effect, and Reward Claim models (Sprint 8 Modules 1–3)."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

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


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class EnemyType(str, Enum):
    MINION = "MINION"
    ELITE = "ELITE"
    MINI_BOSS = "MINI_BOSS"
    BOSS = "BOSS"
    WORLD_BOSS = "WORLD_BOSS"


class EncounterStatus(str, Enum):
    ACTIVE = "ACTIVE"
    VICTORY = "VICTORY"
    DEFEAT = "DEFEAT"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class CombatActionType(str, Enum):
    BASIC_ATTACK = "BASIC_ATTACK"
    MAGIC_ATTACK = "MAGIC_ATTACK"
    SKILL = "SKILL"
    DEFEND = "DEFEND"
    FLEE = "FLEE"


class EnemyDefinition(Base):
    """Reusable server-authoritative enemy definition separated from live encounters."""

    __tablename__ = "enemy_definitions"
    __table_args__ = (
        CheckConstraint("level >= 1", name="ck_enemy_level_pos"),
        CheckConstraint("max_hp > 0", name="ck_enemy_max_hp_pos"),
        CheckConstraint("attack_power >= 0", name="ck_enemy_atk_nonneg"),
        CheckConstraint("defense >= 0", name="ck_enemy_def_nonneg"),
        CheckConstraint("xp_reward >= 0", name="ck_enemy_xp_nonneg"),
        CheckConstraint("gold_reward >= 0", name="ck_enemy_gold_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(
        String(80), unique=True, index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    enemy_type: Mapped[EnemyType] = mapped_column(
        SQLEnum(EnemyType, name="enemytype"),
        default=EnemyType.MINION,
        nullable=False,
        index=True,
    )
    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    difficulty_rating: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    max_hp: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    attack_power: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    magic_power: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    defense: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    magic_defense: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    accuracy: Mapped[float] = mapped_column(Float, default=0.85, nullable=False)
    evasion: Mapped[float] = mapped_column(Float, default=0.05, nullable=False)
    critical_chance: Mapped[float] = mapped_column(Float, default=0.05, nullable=False)
    critical_damage: Mapped[float] = mapped_column(Float, default=1.5, nullable=False)
    xp_reward: Mapped[int] = mapped_column(Integer, default=25, nullable=False)
    gold_reward: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    drop_table: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    status_effects: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    status_resistances: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    is_boss: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )


class CombatEncounter(Base):
    """Live server-authoritative combat encounter instance."""

    __tablename__ = "combat_encounters"
    __table_args__ = (
        CheckConstraint("player_hp >= 0", name="ck_enc_player_hp_nonneg"),
        CheckConstraint("player_max_hp > 0", name="ck_enc_player_max_hp_pos"),
        CheckConstraint("enemy_hp >= 0", name="ck_enc_enemy_hp_nonneg"),
        CheckConstraint("enemy_max_hp > 0", name="ck_enc_enemy_max_hp_pos"),
        CheckConstraint("turn_number >= 0", name="ck_enc_turn_nonneg"),
        Index("ix_combat_enc_hunter_status", "hunter_id", "status"),
        Index("ix_combat_enc_status_expires", "status", "expires_at"),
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
    enemy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("enemy_definitions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dungeon_raid_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("dungeon_raids.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[EncounterStatus] = mapped_column(
        SQLEnum(EncounterStatus, name="encounterstatus"),
        default=EncounterStatus.ACTIVE,
        nullable=False,
        index=True,
    )
    turn_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    player_hp: Mapped[int] = mapped_column(Integer, nullable=False)
    player_max_hp: Mapped[int] = mapped_column(Integer, nullable=False)
    player_mp: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    player_max_mp: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    enemy_hp: Mapped[int] = mapped_column(Integer, nullable=False)
    enemy_max_hp: Mapped[int] = mapped_column(Integer, nullable=False)
    player_defending: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    skill_cooldowns: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    rng_seed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reward_claimed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rewards_snapshot: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    player_stats_snapshot: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    enemy: Mapped[EnemyDefinition] = relationship("EnemyDefinition")
    action_logs: Mapped[list["CombatActionLog"]] = relationship(
        "CombatActionLog",
        back_populates="encounter",
        cascade="all, delete-orphan",
        order_by="CombatActionLog.turn_number.asc(), CombatActionLog.created_at.asc()",
    )
    status_effects: Mapped[list["CombatStatusEffect"]] = relationship(
        "CombatStatusEffect",
        back_populates="encounter",
        cascade="all, delete-orphan",
        order_by="CombatStatusEffect.applied_turn.asc(), CombatStatusEffect.created_at.asc()",
    )


class CombatActionLog(Base):
    """Immutable turn-by-turn combat action history with per-encounter idempotency."""

    __tablename__ = "combat_action_logs"
    __table_args__ = (
        UniqueConstraint(
            "encounter_id",
            "idempotency_key",
            name="uq_combat_action_idem",
        ),
        Index("ix_combat_logs_enc_turn", "encounter_id", "turn_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    encounter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("combat_encounters.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    turn_number: Mapped[int] = mapped_column(Integer, nullable=False)
    actor: Mapped[str] = mapped_column(String(20), nullable=False)
    action_type: Mapped[str] = mapped_column(String(40), nullable=False)
    skill_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("skills.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_hit: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_evaded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_critical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    damage_dealt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    mp_spent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    target_hp_after: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    encounter: Mapped[CombatEncounter] = relationship(
        "CombatEncounter", back_populates="action_logs"
    )


class CombatRewardClaim(Base):
    """DB-enforced unique claim record guaranteeing single payout per encounter."""

    __tablename__ = "combat_reward_claims"
    __table_args__ = (
        UniqueConstraint("encounter_id", name="uq_combat_reward_encounter"),
        Index("ix_combat_reward_hunter", "hunter_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    encounter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("combat_encounters.id", ondelete="CASCADE"),
        nullable=False,
    )
    hunter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    enemy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("enemy_definitions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    xp_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gold_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rewards_snapshot: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    claimed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )


class CombatStatusEffect(Base):
    """Persistent active status effect (buff, debuff, DOT, HOT, CC, shield) on an encounter."""

    __tablename__ = "combat_status_effects"
    __table_args__ = (
        CheckConstraint("remaining_turns >= 0", name="ck_cse_turns_nonneg"),
        CheckConstraint("max_duration >= 1", name="ck_cse_max_dur_pos"),
        CheckConstraint("stacks >= 1", name="ck_cse_stacks_pos"),
        CheckConstraint("stacks <= max_stacks", name="ck_cse_stacks_bounded"),
        CheckConstraint("magnitude >= 0", name="ck_cse_mag_nonneg"),
        CheckConstraint("shield_remaining >= 0", name="ck_cse_shield_nonneg"),
        Index("ix_combat_fx_enc_target", "encounter_id", "target"),
        Index("ix_combat_fx_enc_type_target", "encounter_id", "effect_type", "target"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    encounter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("combat_encounters.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    effect_type: Mapped[str] = mapped_column(String(40), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    source_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    target: Mapped[str] = mapped_column(String(20), nullable=False)
    magnitude: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_percentage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    remaining_turns: Mapped[int] = mapped_column(Integer, nullable=False)
    max_duration: Mapped[int] = mapped_column(Integer, nullable=False)
    stacks: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_stacks: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    stack_policy: Mapped[str] = mapped_column(String(20), default="REFRESH", nullable=False)
    shield_remaining: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    applied_turn: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_tick_turn: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )

    encounter: Mapped[CombatEncounter] = relationship(
        "CombatEncounter", back_populates="status_effects"
    )
