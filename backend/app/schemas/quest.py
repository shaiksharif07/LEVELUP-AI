import uuid
from datetime import datetime
from typing import Any, Generic, List, Optional, TypeVar

from pydantic import BaseModel, Field

from app.models.quest import QuestDifficulty, QuestDomain, QuestFrequency, QuestStatus

T = TypeVar("T")


class QuestFilter(BaseModel):
    status: Optional[QuestStatus] = None
    frequency: Optional[QuestFrequency] = None
    domain: Optional[QuestDomain] = None
    difficulty: Optional[QuestDifficulty] = None
    created_after: Optional[datetime] = None
    created_before: Optional[datetime] = None
    search: Optional[str] = None


class PaginationParams(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    sort: str = Field(default="accepted_at")
    order: str = Field(default="desc")


class PaginationMeta(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int


class PaginatedData(BaseModel, Generic[T]):
    items: List[T]
    meta: PaginationMeta


class ResponseMeta(BaseModel):
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    version: str = "v1"
    request_time_ms: Optional[int] = None


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str = "Success"
    data: Optional[T] = None
    meta: ResponseMeta = Field(default_factory=ResponseMeta)
    correlation_id: Optional[str] = None


class ApiError(BaseModel):
    code: str
    message: str
    details: Optional[dict] = None


class ApiErrorResponse(BaseModel):
    success: bool = False
    error: ApiError
    correlation_id: Optional[str] = None


class QuestRewardDetail(BaseModel):
    reward_type: str
    value: int
    metadata: Optional[dict] = None


class QuestDetailResponse(BaseModel):
    id: uuid.UUID
    quest_id: uuid.UUID
    title: str
    description: str
    frequency: str
    domain: str
    difficulty: str
    classification: str
    status: str
    current_progress: int
    target_progress: int
    completion_percentage: float
    rewards: List[QuestRewardDetail]
    accepted_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None

    @classmethod
    def from_orm_entity(cls, hq: Any) -> "QuestDetailResponse":
        rewards = []
        if hq.quest and hq.quest.rewards:
            for r in hq.quest.rewards:
                rewards.append(
                    QuestRewardDetail(
                        reward_type=r.reward_type.value,
                        value=r.value,
                        metadata=r.metadata_json or {},
                    )
                )
        return cls(
            id=hq.id,
            quest_id=hq.quest_id,
            title=hq.quest.title if hq.quest else "Quest",
            description=hq.quest.description if hq.quest else "",
            frequency=hq.quest.frequency.value if hq.quest else "",
            domain=hq.quest.domain.value if hq.quest else "",
            difficulty=hq.quest.difficulty.value if hq.quest else "",
            classification=hq.quest.classification.value if hq.quest else "",
            status=hq.status.value,
            current_progress=hq.current_progress,
            target_progress=hq.target_progress,
            completion_percentage=hq.completion_percentage,
            rewards=rewards,
            accepted_at=hq.accepted_at,
            completed_at=hq.completed_at,
            expires_at=hq.expires_at,
        )


class QuestProgressRequest(BaseModel):
    increment: int = Field(..., ge=1)


class QuestProgressResponse(BaseModel):
    id: uuid.UUID
    current_progress: int
    target_progress: int
    completion_percentage: float
    status: str


class QuestAcceptResponse(BaseModel):
    id: uuid.UUID
    status: str
    title: str


class QuestCompletionResponse(BaseModel):
    quest: QuestDetailResponse
    rewards: dict


class QuestDashboardResponse(BaseModel):
    active_daily_count: int
    completed_today: int
    weekly_total: int
    active_penalty_count: int
    streak: int
