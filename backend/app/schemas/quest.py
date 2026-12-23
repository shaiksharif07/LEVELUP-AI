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


class QuestObjectiveDetail(BaseModel):
    id: uuid.UUID
    objective_type: str
    target_key: Optional[str] = None
    description: Optional[str] = None
    current_value: int
    target_value: int
    is_completed: bool
    completed_at: Optional[datetime] = None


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
    objectives: List[QuestObjectiveDetail] = Field(default_factory=list)
    prerequisite_quest_id: Optional[uuid.UUID] = None
    chain_id: Optional[str] = None
    chain_order: int = 0
    is_repeatable: bool = False
    repeat_count: int = 0
    accepted_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    claimed_at: Optional[datetime] = None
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
        objectives = [
            QuestObjectiveDetail(
                id=obj.id,
                objective_type=obj.objective_type,
                target_key=obj.target_key,
                description=obj.description,
                current_value=obj.current_value,
                target_value=obj.target_value,
                is_completed=obj.is_completed,
                completed_at=obj.completed_at,
            )
            for obj in (getattr(hq, "objectives", None) or [])
        ]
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
            objectives=objectives,
            prerequisite_quest_id=getattr(hq.quest, "prerequisite_quest_id", None) if hq.quest else None,
            chain_id=getattr(hq.quest, "chain_id", None) if hq.quest else None,
            chain_order=getattr(hq.quest, "chain_order", 0) if hq.quest else 0,
            is_repeatable=bool(getattr(hq.quest, "is_repeatable", False)) if hq.quest else False,
            repeat_count=int(getattr(hq, "repeat_count", 0) or 0),
            accepted_at=hq.accepted_at,
            completed_at=hq.completed_at,
            claimed_at=getattr(hq, "claimed_at", None),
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
