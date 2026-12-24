"""Pydantic v2 DTO schemas for Combat, Enemies, Encounters, and Action Logs (Sprint 8 Modules 1–2)."""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.combat import CombatActionType, EncounterStatus, EnemyType
from app.schemas.common import PaginationMeta


class EnemyDropEntry(BaseModel):
    item_name: str = Field(..., min_length=1, max_length=100)
    item_type: str = Field(default="consumable", max_length=40)
    rarity: str = Field(default="Common", max_length=30)
    quantity: int = Field(default=1, ge=1, le=99)
    chance: float = Field(default=1.0, ge=0.0, le=1.0)


class CreateEnemyRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = Field(None, max_length=255)
    enemy_type: EnemyType = EnemyType.MINION
    level: int = Field(1, ge=1, le=500)
    difficulty_rating: int = Field(10, ge=1, le=1000)
    max_hp: int = Field(100, ge=1, le=10_000_000)
    attack_power: int = Field(15, ge=0, le=1_000_000)
    magic_power: int = Field(10, ge=0, le=1_000_000)
    defense: int = Field(10, ge=0, le=1_000_000)
    magic_defense: int = Field(10, ge=0, le=1_000_000)
    accuracy: float = Field(0.85, ge=0.1, le=1.0)
    evasion: float = Field(0.05, ge=0.0, le=0.75)
    critical_chance: float = Field(0.05, ge=0.0, le=0.8)
    critical_damage: float = Field(1.5, ge=1.0, le=5.0)
    xp_reward: int = Field(25, ge=0, le=1_000_000)
    gold_reward: int = Field(10, ge=0, le=1_000_000)
    drop_table: Optional[List[EnemyDropEntry]] = None
    is_boss: bool = False


class EnemySchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    description: Optional[str] = None
    enemy_type: EnemyType
    level: int
    difficulty_rating: int
    max_hp: int
    attack_power: int
    magic_power: int
    defense: int
    magic_defense: int
    accuracy: float
    evasion: float
    critical_chance: float
    critical_damage: float
    xp_reward: int
    gold_reward: int
    is_boss: bool
    is_active: bool


class EnemyListResponse(BaseModel):
    items: List[EnemySchema]
    pagination: PaginationMeta


class StartEncounterRequest(BaseModel):
    enemy_id: uuid.UUID
    dungeon_raid_id: Optional[uuid.UUID] = None
    duration_minutes: int = Field(default=30, ge=1, le=240)


class SubmitCombatActionRequest(BaseModel):
    """Server-authoritative action payload — never accepts damage, HP, or outcome."""

    action_type: CombatActionType = CombatActionType.BASIC_ATTACK
    skill_id: Optional[uuid.UUID] = None
    idempotency_key: Optional[str] = Field(None, min_length=1, max_length=128)


class CombatActionLogSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    turn_number: int
    actor: str
    action_type: str
    skill_id: Optional[uuid.UUID] = None
    is_hit: bool
    is_evaded: bool
    is_critical: bool
    damage_dealt: int
    mp_spent: int
    target_hp_after: int
    summary: str
    created_at: datetime


class CombatEncounterSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    hunter_id: uuid.UUID
    enemy_id: uuid.UUID
    enemy_name: Optional[str] = None
    enemy_code: Optional[str] = None
    is_boss: bool = False
    dungeon_raid_id: Optional[uuid.UUID] = None
    status: EncounterStatus
    turn_number: int
    player_hp: int
    player_max_hp: int
    player_mp: int
    player_max_mp: int
    enemy_hp: int
    enemy_max_hp: int
    player_defending: bool
    skill_cooldowns: Dict[str, int] = Field(default_factory=dict)
    reward_claimed: bool
    rewards_snapshot: Optional[Dict[str, Any]] = None
    player_stats_snapshot: Optional[Dict[str, Any]] = None
    expires_at: Optional[datetime] = None
    started_at: datetime
    ended_at: Optional[datetime] = None
    action_logs: List[CombatActionLogSchema] = Field(default_factory=list)


class CombatEncounterListResponse(BaseModel):
    items: List[CombatEncounterSchema]
    pagination: PaginationMeta


class CombatTurnResponse(BaseModel):
    encounter: CombatEncounterSchema
    actions_executed: List[CombatActionLogSchema]
    replayed: bool = False
