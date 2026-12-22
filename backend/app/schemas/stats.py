import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class AttributeSpend(BaseModel):
    """
    Schema for spending unspent attribute points.
    """
    strength: int = Field(default=0, ge=0)
    agility: int = Field(default=0, ge=0)
    vitality: int = Field(default=0, ge=0)
    intelligence: int = Field(default=0, ge=0)
    perception: int = Field(default=0, ge=0)
    discipline: int = Field(default=0, ge=0)
    knowledge: int = Field(default=0, ge=0)
    charisma: int = Field(default=0, ge=0)


class AttributeDetail(BaseModel):
    name: str
    current_value: int
    growth_rate: float
    source_of_increase: str
    last_updated: datetime

    class Config:
        from_attributes = True


class InventoryItemSchema(BaseModel):
    id: uuid.UUID
    item_name: str
    item_type: str
    quantity: int
    rarity: str
    power_bonus: int
    is_equipped: bool
    acquired_at: datetime

    class Config:
        from_attributes = True


class AchievementSchema(BaseModel):
    name: str
    description: str
    xp_reward: int
    icon: str
    unlocked_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class TimelineEntrySchema(BaseModel):
    event_type: str
    source: str
    title: str
    details: str
    created_at: datetime

    class Config:
        from_attributes = True


class NotificationSchema(BaseModel):
    id: uuid.UUID
    title: str
    message: str
    is_read: bool
    created_at: datetime

    class Config:
        from_attributes = True


class SystemInfoSchema(BaseModel):
    version: str
    hunter_rank_progress: float
    active_multiplier: float


class DashboardResponse(BaseModel):
    username: str
    guild: str
    level: int
    xp: int
    xp_required: int
    power_score: int
    rank: str
    class_type: str
    title: str
    status: str
    streak: int
    unspent_points: int
    
    gold: int
    energy: int
    max_energy: int
    health: int
    max_health: int
    
    today_xp: int
    next_rank_progress: float
    
    attributes: List[AttributeDetail]
    inventory: List[InventoryItemSchema]
    unlocked_achievements: List[AchievementSchema]
    timeline: List[TimelineEntrySchema]
    notifications: List[NotificationSchema]
    
    system: SystemInfoSchema

    class Config:
        from_attributes = True
