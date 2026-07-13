import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    level: int
    xp: int
    rank: str
    stat_points: int
    strength: int
    agility: int
    vitality: int
    intelligence: int
    sense: int
    discipline: int
    knowledge: int
    charisma: int
    gold: int
    energy: int
    max_energy: int
    health: int
    max_health: int
    updated_at: datetime


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: EmailStr
    role: str
    is_active: bool
    is_verified: bool
    created_at: datetime
    profile: ProfileResponse | None = None


class UserRegister(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, pattern="^[a-zA-Z0-9_-]+$")
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)


class UserLogin(BaseModel):
    email_or_username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: str


class RefreshRequest(BaseModel):
    refresh_token: str


class EmailVerificationRequest(BaseModel):
    token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=8, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class SpendAttributesRequest(BaseModel):
    strength: int = Field(0, ge=0)
    agility: int = Field(0, ge=0)
    vitality: int = Field(0, ge=0)
    intelligence: int = Field(0, ge=0)
    sense: int = Field(0, ge=0)
    discipline: int = Field(0, ge=0)
    knowledge: int = Field(0, ge=0)
    charisma: int = Field(0, ge=0)


class AchievementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    xp_reward: int
    icon: str


class HunterDashboardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hunter_name: str
    level: int
    rank: str
    xp_current: int
    xp_next_level: int
    xp_percentage: float
    gold: int
    energy: int
    max_energy: int
    health: int
    max_health: int
    
    # Attributes
    strength: int
    agility: int
    vitality: int
    intelligence: int
    sense: int
    discipline: int
    knowledge: int
    charisma: int
    unspent_points: int
    
    unlocked_achievements: list[AchievementResponse]


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_name: str | None
    browser: str | None
    os: str | None
    ip_address: str | None
    created_at: datetime
    last_active: datetime
    is_revoked: bool
