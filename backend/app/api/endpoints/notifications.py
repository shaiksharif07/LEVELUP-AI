"""FastAPI REST endpoints for persistent user notifications (Sprint 7 Module 5)."""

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
from app.core.config import settings
from app.core.rate_limit import RateLimiter
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.activity import NotificationCategory
from app.models.user import User
from app.schemas.common import ApiEnvelope
from app.schemas.notification import (
    MarkAllReadResponse,
    NotificationListResponse,
    NotificationSchema,
    UnreadCountResponse,
)
from app.services.notification_service import NotificationService

router = APIRouter()


def get_notification_service() -> NotificationService:
    return NotificationService()


@router.get(
    "",
    response_model=ApiEnvelope[NotificationListResponse],
    status_code=status.HTTP_200_OK,
    summary="List authenticated player's notification inbox",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def list_notifications(
    request: Request,
    category: Optional[NotificationCategory] = Query(None),
    is_read: Optional[bool] = Query(None),
    include_archived: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_notifications(
            uow=uow,
            user_id=current_user.id,
            category=category.value if category is not None else None,
            is_read=is_read,
            include_archived=include_archived,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            NotificationListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/unread-count",
    response_model=ApiEnvelope[UnreadCountResponse],
    status_code=status.HTTP_200_OK,
    summary="Get unread non-archived notification count",
    responses=standard_error_responses(),
)
def get_unread_count(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        count = service.get_unread_count(uow=uow, user_id=current_user.id)
        return success_envelope(request, UnreadCountResponse(unread_count=count))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/read-all",
    response_model=ApiEnvelope[MarkAllReadResponse],
    status_code=status.HTTP_200_OK,
    summary="Mark all unread notifications as read",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def mark_all_read(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        updated = service.mark_all_as_read(uow=uow, user_id=current_user.id)
        return success_envelope(request, MarkAllReadResponse(updated_count=updated))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{notification_id}/read",
    response_model=ApiEnvelope[NotificationSchema],
    status_code=status.HTTP_200_OK,
    summary="Mark an individual notification as read",
    responses=standard_error_responses(),
)
def mark_notification_read(
    request: Request,
    notification_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.mark_as_read(
                uow=uow, notification_id=notification_id, user_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{notification_id}/archive",
    response_model=ApiEnvelope[NotificationSchema],
    status_code=status.HTTP_200_OK,
    summary="Archive a notification (soft archival)",
    responses=standard_error_responses(),
)
def archive_notification(
    request: Request,
    notification_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.archive_notification(
                uow=uow, notification_id=notification_id, user_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.delete(
    "/{notification_id}",
    response_model=ApiEnvelope[dict],
    status_code=status.HTTP_200_OK,
    summary="Delete a notification owned by the authenticated player",
    responses=standard_error_responses(),
)
def delete_notification(
    request: Request,
    notification_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        service.delete_notification(
            uow=uow, notification_id=notification_id, user_id=current_user.id
        )
        return success_envelope(
            request, {"status": "deleted", "id": str(notification_id)}
        )
    except Exception as exc:
        return map_domain_exception(request, exc)
