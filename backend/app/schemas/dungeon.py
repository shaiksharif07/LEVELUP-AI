import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.dungeon import DungeonInstanceStatus, DungeonRaidStatus
from app.models.user import HunterRank


class RewardContextSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    base_xp: int
    base_gold: int
    difficulty_multiplier: float
    streak_multiplier: float
    event_multiplier: float = 1.0
    final_xp: int
    final_gold: int
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DungeonTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str
    rank_requirement: HunterRank
    time_limit_seconds: int
    base_xp: int
    base_gold: int
    boss_name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class DungeonInstanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_id: uuid.UUID
    status: DungeonInstanceStatus
    difficulty_modifier: float
    created_at: datetime
    template: Optional[DungeonTemplateResponse] = None


class DungeonRaidResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    hunter_id: uuid.UUID
    instance_id: uuid.UUID
    status: DungeonRaidStatus
    started_at: datetime
    expires_at: datetime
    completed_at: Optional[datetime] = None
    reward_context: Optional[RewardContextSchema] = None
    metadata_json: Optional[Dict[str, Any]] = None
    instance: Optional[DungeonInstanceResponse] = None
    remaining_seconds: int = 0

    @classmethod
    def from_orm_entity(cls, raid: Any) -> "DungeonRaidResponse":
        """
        Custom factory to populate remaining_seconds dynamically at the time of conversion.
        """
        now = datetime.now(timezone.utc)
        rem = 0
        if raid.status == DungeonRaidStatus.ACTIVE:
            expires_at = raid.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            rem = max(0, int((expires_at - now).total_seconds()))
            
        reward_ctx = None
        if raid.reward_context:
            reward_ctx = RewardContextSchema.model_validate(raid.reward_context)

        return cls(
            id=raid.id,
            hunter_id=raid.hunter_id,
            instance_id=raid.instance_id,
            status=raid.status,
            started_at=raid.started_at,
            expires_at=raid.expires_at,
            completed_at=raid.completed_at,
            reward_context=reward_ctx,
            metadata_json=raid.metadata_json,
            instance=DungeonInstanceResponse.model_validate(raid.instance) if raid.instance else None,
            remaining_seconds=rem,
        )


class DungeonRaidHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: List[DungeonRaidResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
