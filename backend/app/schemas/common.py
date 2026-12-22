"""Shared Pydantic v2 response envelopes and pagination DTOs for Sprint 6 APIs."""

from datetime import datetime, timezone
from typing import Any, Generic, List, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ApiErrorDetail(BaseModel):
    """Structured error object included in standardized failure envelopes."""

    code: str
    message: str
    details: Optional[Any] = None


class ApiEnvelope(BaseModel, Generic[T]):
    """Standard Sprint 6 API response envelope."""

    model_config = ConfigDict(from_attributes=True)

    success: bool = True
    data: Optional[T] = None
    error: Optional[ApiErrorDetail] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PaginationMeta(BaseModel):
    """Pagination metadata returned alongside list payloads."""

    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)


class PaginatedData(BaseModel, Generic[T]):
    """Generic paginated container DTO."""

    items: List[T]
    pagination: PaginationMeta
