"""FastAPI REST endpoints for privacy-aware Activity Feed (Sprint 7 Module 5)."""

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.responses import (
    build_pagination,
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.rate_limit import RateLimiter
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.activity import ActivityCategory
from app.models.user import User
from app.schemas.activity import ActivityFeedResponse
from app.schemas.common import ApiEnvelope
from app.services.activity_service import ActivityService

router = APIRouter()


def get_activity_service() -> ActivityService:
    return ActivityService()


@router.get(
    "",
    response_model=ApiEnvelope[ActivityFeedResponse],
    status_code=status.HTTP_200_OK,
    summary="Get personalized privacy-filtered activity feed",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def get_activity_feed(
    request: Request,
    category: Optional[ActivityCategory] = Query(None),
    guild_id: Optional[uuid.UUID] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ActivityService = Depends(get_activity_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_feed(
            uow=uow,
            viewer=current_user,
            category=category.value if category is not None else None,
            guild_id=guild_id,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            ActivityFeedResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/me",
    response_model=ApiEnvelope[ActivityFeedResponse],
    status_code=status.HTTP_200_OK,
    summary="Get authenticated player's own activity timeline",
    responses=standard_error_responses(),
)
def get_my_activity(
    request: Request,
    category: Optional[ActivityCategory] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ActivityService = Depends(get_activity_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_player_activity(
            uow=uow,
            viewer=current_user,
            target_user_id=current_user.id,
            category=category.value if category is not None else None,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            ActivityFeedResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/players/{user_id}",
    response_model=ApiEnvelope[ActivityFeedResponse],
    status_code=status.HTTP_200_OK,
    summary="Get a player's visible activity timeline",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def get_player_activity(
    request: Request,
    user_id: uuid.UUID,
    category: Optional[ActivityCategory] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ActivityService = Depends(get_activity_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_player_activity(
            uow=uow,
            viewer=current_user,
            target_user_id=user_id,
            category=category.value if category is not None else None,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            ActivityFeedResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/guilds/{guild_id}",
    response_model=ApiEnvelope[ActivityFeedResponse],
    status_code=status.HTTP_200_OK,
    summary="Get a guild's activity feed",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def get_guild_activity(
    request: Request,
    guild_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: ActivityService = Depends(get_activity_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_guild_activity(
            uow=uow,
            viewer=current_user,
            guild_id=guild_id,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            ActivityFeedResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)
