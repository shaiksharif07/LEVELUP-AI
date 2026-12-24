import time
import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.exceptions import ForbiddenException
from app.core.rate_limit import RateLimiter
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.quest_generation_engine import QuestGenerationEngine
from app.engines.quest_lifecycle_engine import QuestLifecycleEngine
from app.engines.reward_engine import RewardEngine
from app.models.quest import QuestDifficulty, QuestDomain, QuestFrequency, QuestStatus
from app.models.user import User
from app.repositories.hunter_quest_repository import SQLAlchemyHunterQuestRepository
from app.repositories.quest_template_repository import SQLAlchemyQuestTemplateRepository
from app.schemas.quest import (
    ApiResponse,
    PaginatedData,
    PaginationParams,
    QuestAcceptResponse,
    QuestCompletionResponse,
    QuestDashboardResponse,
    QuestDetailResponse,
    QuestFilter,
    QuestProgressRequest,
    QuestProgressResponse,
    ResponseMeta,
)
from app.services.quest_command_service import QuestCommandService
from app.services.quest_query_service import QuestQueryService

API_VERSION = "v1"
router = APIRouter()


# -----------------------------------------------------------------------------
# Dependency Injections
# -----------------------------------------------------------------------------


def get_quest_command_service() -> QuestCommandService:
    return QuestCommandService(
        hunter_quest_repository=SQLAlchemyHunterQuestRepository(),
        quest_template_repository=SQLAlchemyQuestTemplateRepository(),
        generation_engine=QuestGenerationEngine(),
        lifecycle_engine=QuestLifecycleEngine(),
        reward_engine=RewardEngine(),
    )


def get_quest_query_service() -> QuestQueryService:
    return QuestQueryService(hunter_quest_repository=SQLAlchemyHunterQuestRepository())


# -----------------------------------------------------------------------------
# Response Enveloping Helpers
# -----------------------------------------------------------------------------


def wrap_success(
    data: Any = None,
    message: str = "Success",
    correlation_id: Optional[str] = None,
    start_time: Optional[float] = None,
) -> dict:
    processing_time = None
    if start_time:
        processing_time = int((time.time() - start_time) * 1000)

    meta = ResponseMeta(
        timestamp=datetime.now(timezone.utc),
        version=API_VERSION,
        request_time_ms=processing_time,
    )

    # We output a dictionary conforming exactly to the ApiResponse schema
    return {
        "success": True,
        "message": message,
        "data": data,
        "meta": meta.model_dump(),
        "correlation_id": correlation_id,
    }


def wrap_error(
    status_code: int,
    code: str,
    message: str,
    correlation_id: Optional[str] = None,
    details: Optional[dict] = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "success": False,
            "error": {
                "code": code,
                "message": message,
                "details": details or {},
            },
            "correlation_id": correlation_id,
        },
    )


# -----------------------------------------------------------------------------
# REST Endpoints
# -----------------------------------------------------------------------------


@router.post(
    "/generate",
    response_model=ApiResponse[List[QuestDetailResponse]],
    summary="Generate Daily Quests",
    description="Generates active daily quests for the authenticated hunter.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=10, window_seconds=60))],
)
def generate_quests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        quests = command_service.generate_quests(uow, current_user.id)
        data = [QuestDetailResponse.from_orm_entity(q).model_dump() for q in quests]
        return wrap_success(
            data, "Quests generated successfully.", x_correlation_id, t0
        )
    except ValueError as e:
        return wrap_error(
            status.HTTP_400_BAD_REQUEST, "GENERATION_ERROR", str(e), x_correlation_id
        )
    except Exception:
        return wrap_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected error occurred.",
            x_correlation_id,
        )


@router.get(
    "",
    response_model=ApiResponse[PaginatedData[QuestDetailResponse]],
    summary="List Active Quests",
    description="Lists active/available quests for the authenticated hunter with filtering and pagination.",
    tags=["Quest"],
)
def list_active_quests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    status_filter: Optional[QuestStatus] = Query(None, alias="status"),
    frequency: Optional[QuestFrequency] = Query(None),
    domain: Optional[QuestDomain] = Query(None),
    difficulty: Optional[QuestDifficulty] = Query(None),
    created_after: Optional[datetime] = Query(None),
    created_before: Optional[datetime] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort: str = Query("accepted_at"),
    order: str = Query("desc"),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    query_service: QuestQueryService = Depends(get_quest_query_service),
) -> Any:
    t0 = time.time()
    try:
        filters = QuestFilter(
            status=status_filter,
            frequency=frequency,
            domain=domain,
            difficulty=difficulty,
            created_after=created_after,
            created_before=created_before,
            search=search,
        )
        pagination = PaginationParams(
            page=page, page_size=page_size, sort=sort, order=order
        )
        quests, total = query_service.list_active_quests(
            db, current_user.id, filters, pagination
        )

        items = [QuestDetailResponse.from_orm_entity(q).model_dump() for q in quests]
        total_pages = max(1, (total + page_size - 1) // page_size)

        paginated_data = {
            "items": items,
            "meta": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": total_pages,
            },
        }
        return wrap_success(
            paginated_data, "Active quests retrieved.", x_correlation_id, t0
        )
    except Exception:
        return wrap_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected error occurred.",
            x_correlation_id,
        )


@router.get(
    "/dashboard",
    response_model=ApiResponse[QuestDashboardResponse],
    summary="Get Quest Dashboard Stats",
    description="Returns high-level daily and weekly quest metrics.",
    tags=["Quest"],
)
def get_quest_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    query_service: QuestQueryService = Depends(get_quest_query_service),
) -> Any:
    t0 = time.time()
    try:
        stats = query_service.get_quest_dashboard(db, current_user.id)
        return wrap_success(
            stats, "Quest dashboard statistics retrieved.", x_correlation_id, t0
        )
    except Exception:
        return wrap_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected error occurred.",
            x_correlation_id,
        )


@router.get(
    "/history",
    response_model=ApiResponse[PaginatedData[QuestDetailResponse]],
    summary="List Quest History",
    description="Lists past completed, failed, and archived quests.",
    tags=["Quest"],
)
def get_quest_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort: str = Query("completed_at"),
    order: str = Query("desc"),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    query_service: QuestQueryService = Depends(get_quest_query_service),
) -> Any:
    t0 = time.time()
    try:
        pagination = PaginationParams(
            page=page, page_size=page_size, sort=sort, order=order
        )
        quests, total = query_service.get_quest_history(db, current_user.id, pagination)

        items = [QuestDetailResponse.from_orm_entity(q).model_dump() for q in quests]
        total_pages = max(1, (total + page_size - 1) // page_size)

        paginated_data = {
            "items": items,
            "meta": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": total_pages,
            },
        }
        return wrap_success(
            paginated_data, "Quest history retrieved.", x_correlation_id, t0
        )
    except Exception:
        return wrap_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected error occurred.",
            x_correlation_id,
        )


@router.get(
    "/active",
    response_model=ApiResponse[PaginatedData[QuestDetailResponse]],
    summary="List Currently Active Quests",
    description="Lists quests currently ACCEPTED or IN_PROGRESS with per-objective progress.",
    tags=["Quest"],
)
def get_active_quests_only(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
) -> Any:
    t0 = time.time()
    try:
        from sqlalchemy import func, select
        from sqlalchemy.orm import selectinload

        from app.models.quest import HunterQuest

        base = (
            select(HunterQuest)
            .options(selectinload(HunterQuest.objectives), selectinload(HunterQuest.quest))
            .where(
                HunterQuest.hunter_id == current_user.id,
                HunterQuest.status.in_([QuestStatus.ACCEPTED, QuestStatus.IN_PROGRESS]),
            )
        )
        total = int(
            db.execute(select(func.count()).select_from(base.subquery())).scalar_one() or 0
        )
        rows = (
            db.execute(
                base.order_by(HunterQuest.accepted_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        items = [QuestDetailResponse.from_orm_entity(q).model_dump() for q in rows]
        total_pages = max(1, (total + page_size - 1) // page_size)
        return wrap_success(
            {
                "items": items,
                "meta": {
                    "page": page,
                    "page_size": page_size,
                    "total": total,
                    "total_pages": total_pages,
                },
            },
            "Active quests retrieved.",
            x_correlation_id,
            t0,
        )
    except Exception:
        return wrap_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", "An unexpected error occurred.", x_correlation_id
        )


@router.get(
    "/progress",
    response_model=ApiResponse[List[QuestDetailResponse]],
    summary="Get Objective Progress Breakdown",
    description="Returns all active/completed quest objective progress for the authenticated hunter.",
    tags=["Quest"],
)
def get_quest_progress_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
) -> Any:
    t0 = time.time()
    try:
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload

        from app.models.quest import HunterQuest

        rows = (
            db.execute(
                select(HunterQuest)
                .options(selectinload(HunterQuest.objectives), selectinload(HunterQuest.quest))
                .where(
                    HunterQuest.hunter_id == current_user.id,
                    HunterQuest.status.in_(
                        [
                            QuestStatus.ACCEPTED,
                            QuestStatus.IN_PROGRESS,
                            QuestStatus.COMPLETED,
                            QuestStatus.VERIFIED,
                        ]
                    ),
                )
                .order_by(HunterQuest.last_updated.desc())
                .limit(100)
            )
            .scalars()
            .all()
        )
        items = [QuestDetailResponse.from_orm_entity(q).model_dump() for q in rows]
        return wrap_success(items, "Quest progress retrieved.", x_correlation_id, t0)
    except Exception:
        return wrap_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", "An unexpected error occurred.", x_correlation_id
        )


@router.get(
    "/{id}",
    response_model=ApiResponse[QuestDetailResponse],
    summary="Get Specific Quest",
    description="Retrieves active hunter quest status by ID.",
    tags=["Quest"],
)
def get_quest_by_id(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    query_service: QuestQueryService = Depends(get_quest_query_service),
) -> Any:
    t0 = time.time()
    try:
        hq = query_service.get_quest_by_id(db, current_user.id, id)
        if not hq:
            return wrap_error(
                status.HTTP_404_NOT_FOUND,
                "QUEST_NOT_FOUND",
                "Quest not found.",
                x_correlation_id,
            )
        data = QuestDetailResponse.from_orm_entity(hq).model_dump()
        return wrap_success(data, "Quest details retrieved.", x_correlation_id, t0)
    except Exception:
        return wrap_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected error occurred.",
            x_correlation_id,
        )


@router.post(
    "/{id}/accept",
    response_model=ApiResponse[QuestAcceptResponse],
    summary="Accept Available Quest",
    description="Transitions an available quest to ACCEPTED state.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=10, window_seconds=60))],
)
def accept_quest(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        hq = command_service.accept_quest(uow, current_user.id, id)
        data = {
            "id": hq.id,
            "status": hq.status.value,
            "title": hq.quest.title,
        }
        return wrap_success(data, "Quest accepted successfully.", x_correlation_id, t0)
    except ValueError as e:
        return wrap_error(
            status.HTTP_404_NOT_FOUND, "QUEST_NOT_FOUND", str(e), x_correlation_id
        )
    except ForbiddenException as e:
        return wrap_error(
            status.HTTP_403_FORBIDDEN, e.code, e.message, x_correlation_id
        )
    except Exception as e:
        return wrap_error(
            status.HTTP_400_BAD_REQUEST, "STATE_ERROR", str(e), x_correlation_id
        )


@router.post(
    "/{id}/start",
    response_model=ApiResponse[QuestDetailResponse],
    summary="Start Accepted Quest",
    description="Transitions an accepted quest to IN_PROGRESS state.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=10, window_seconds=60))],
)
def start_quest(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        hq = command_service.start_quest(uow, current_user.id, id)
        data = QuestDetailResponse.from_orm_entity(hq).model_dump()
        return wrap_success(data, "Quest started successfully.", x_correlation_id, t0)
    except ValueError as e:
        return wrap_error(
            status.HTTP_404_NOT_FOUND, "QUEST_NOT_FOUND", str(e), x_correlation_id
        )
    except ForbiddenException as e:
        return wrap_error(
            status.HTTP_403_FORBIDDEN, e.code, e.message, x_correlation_id
        )
    except Exception as e:
        return wrap_error(
            status.HTTP_400_BAD_REQUEST, "STATE_ERROR", str(e), x_correlation_id
        )


@router.patch(
    "/{id}/progress",
    response_model=ApiResponse[QuestProgressResponse],
    summary="Update Quest Progress",
    description="Increments progress values and auto-completes the quest if completion targets are met.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def update_progress(
    id: uuid.UUID,
    request: QuestProgressRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        hq = command_service.update_progress(
            uow, current_user.id, id, request.increment
        )
        data = {
            "id": hq.id,
            "current_progress": hq.current_progress,
            "target_progress": hq.target_progress,
            "completion_percentage": hq.completion_percentage,
            "status": hq.status.value,
        }
        return wrap_success(
            data, "Progress updated successfully.", x_correlation_id, t0
        )
    except ValueError as e:
        return wrap_error(
            status.HTTP_404_NOT_FOUND, "QUEST_NOT_FOUND", str(e), x_correlation_id
        )
    except ForbiddenException as e:
        return wrap_error(
            status.HTTP_403_FORBIDDEN, e.code, e.message, x_correlation_id
        )
    except Exception as e:
        return wrap_error(
            status.HTTP_400_BAD_REQUEST, "STATE_ERROR", str(e), x_correlation_id
        )


@router.post(
    "/{id}/verify",
    response_model=ApiResponse[QuestDetailResponse],
    summary="Verify Completed Quest",
    description="Validates target goals and transitions the quest to VERIFIED state.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=10, window_seconds=60))],
)
def verify_quest(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        hq = command_service.verify_quest(uow, current_user.id, id)
        data = QuestDetailResponse.from_orm_entity(hq).model_dump()
        return wrap_success(data, "Quest verified successfully.", x_correlation_id, t0)
    except ValueError as e:
        return wrap_error(
            status.HTTP_404_NOT_FOUND, "QUEST_NOT_FOUND", str(e), x_correlation_id
        )
    except Exception as e:
        return wrap_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "VERIFICATION_ERROR",
            str(e),
            x_correlation_id,
        )


@router.post(
    "/{id}/reward",
    response_model=ApiResponse[QuestCompletionResponse],
    summary="Claim Quest Rewards",
    description="Distributes scaled gold/XP/item rewards and logs status updates.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=10, window_seconds=60))],
)
def reward_quest(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        hq, rewards_data = command_service.reward_quest(uow, current_user.id, id)

        data = {
            "quest": QuestDetailResponse.from_orm_entity(hq).model_dump(),
            "rewards": rewards_data,
        }
        return wrap_success(data, "Rewards claimed successfully.", x_correlation_id, t0)
    except ValueError as e:
        return wrap_error(
            status.HTTP_404_NOT_FOUND, "QUEST_NOT_FOUND", str(e), x_correlation_id
        )
    except Exception as e:
        return wrap_error(
            status.HTTP_400_BAD_REQUEST, "REWARD_ERROR", str(e), x_correlation_id
        )


@router.post(
    "/{id}/claim",
    response_model=ApiResponse[QuestCompletionResponse],
    summary="Atomically Claim Completed Quest Rewards",
    description="Claims rewards for a COMPLETED or VERIFIED quest atomically and idempotently.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=10, window_seconds=60))],
)
def claim_quest(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        hq, rewards_data = command_service.claim_quest(uow, current_user.id, id)
        data = {
            "quest": QuestDetailResponse.from_orm_entity(hq).model_dump(),
            "rewards": rewards_data,
        }
        return wrap_success(data, "Rewards claimed successfully.", x_correlation_id, t0)
    except ValueError as e:
        return wrap_error(
            status.HTTP_404_NOT_FOUND, "QUEST_NOT_FOUND", str(e), x_correlation_id
        )
    except Exception as e:
        return wrap_error(
            status.HTTP_409_CONFLICT, "CLAIM_ERROR", str(e), x_correlation_id
        )


@router.post(
    "/{id}/archive",
    response_model=ApiResponse[QuestDetailResponse],
    summary="Archive Quest",
    description="Transitions a rewarded or failed quest to ARCHIVED state.",
    tags=["Quest"],
    dependencies=[Depends(RateLimiter(limit=10, window_seconds=60))],
)
def archive_quest(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_correlation_id: Optional[str] = Header(None, alias="X-Correlation-ID"),
    command_service: QuestCommandService = Depends(get_quest_command_service),
) -> Any:
    t0 = time.time()
    try:
        uow = SQLAlchemyUnitOfWork(db)
        hq = command_service.archive_quest(uow, current_user.id, id)
        data = QuestDetailResponse.from_orm_entity(hq).model_dump()
        return wrap_success(data, "Quest archived successfully.", x_correlation_id, t0)
    except ValueError as e:
        return wrap_error(
            status.HTTP_404_NOT_FOUND, "QUEST_NOT_FOUND", str(e), x_correlation_id
        )
    except ForbiddenException as e:
        return wrap_error(
            status.HTTP_403_FORBIDDEN, e.code, e.message, x_correlation_id
        )
    except Exception as e:
        return wrap_error(
            status.HTTP_400_BAD_REQUEST, "STATE_ERROR", str(e), x_correlation_id
        )
