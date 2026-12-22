"""Admin-only observability endpoints for the transactional outbox (ADR-015)."""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import RequireRole, get_db
from app.api.responses import (
    build_pagination,
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.config import settings
from app.models.outbox import OutboxStatus
from app.models.user import User, UserRole
from app.repositories.outbox_repository import OutboxRepository
from app.schemas.common import ApiEnvelope
from app.schemas.observability import (
    OutboxEventListResponse,
    OutboxEventSummarySchema,
    OutboxSummaryResponse,
)

router = APIRouter()


def get_outbox_repository() -> OutboxRepository:
    return OutboxRepository()


@router.get(
    "/outbox/summary",
    response_model=ApiEnvelope[OutboxSummaryResponse],
    status_code=status.HTTP_200_OK,
    summary="Get transactional outbox operational summary",
    description="ADMIN-only aggregate status counts including expired PROCESSING leases. Excludes event payloads and user PII.",
    responses=standard_error_responses(),
)
def get_outbox_summary(
    request: Request,
    _admin: User = Depends(RequireRole([UserRole.ADMIN])),
    db: Session = Depends(get_db),
    repo: OutboxRepository = Depends(get_outbox_repository),
):
    try:
        counts = repo.get_summary(db)
        payload = OutboxSummaryResponse(
            outbox_enabled=settings.OUTBOX_ENABLED,
            **counts,
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/outbox/events",
    response_model=ApiEnvelope[OutboxEventListResponse],
    status_code=status.HTTP_200_OK,
    summary="List transactional outbox event summaries",
    description="ADMIN-only paginated outbox diagnostics with status, event type, and expired-lease filters. Raw payloads and user IDs are redacted.",
    responses=standard_error_responses(),
)
def list_outbox_events(
    request: Request,
    event_status: Optional[OutboxStatus] = Query(
        None, alias="status", description="Filter by outbox event status"
    ),
    event_type: Optional[str] = Query(
        None, max_length=100, description="Filter by domain event type"
    ),
    expired_only: bool = Query(
        False, description="Only return PROCESSING events whose lease has expired"
    ),
    page: int = Query(1, ge=1, description="1-indexed page number"),
    page_size: int = Query(20, ge=1, le=100, description="Events per page (max 100)"),
    _admin: User = Depends(RequireRole([UserRole.ADMIN])),
    db: Session = Depends(get_db),
    repo: OutboxRepository = Depends(get_outbox_repository),
):
    try:
        offset = (page - 1) * page_size
        rows, total = repo.list_events(
            db,
            status=event_status,
            event_type=event_type,
            expired_only=expired_only,
            offset=offset,
            limit=page_size,
        )
        items = [
            OutboxEventSummarySchema(
                id=row.id,
                event_type=row.event_type,
                source=row.source,
                status=row.status,
                attempts=row.attempts,
                max_attempts=row.max_attempts,
                available_at=row.available_at,
                locked_by=row.locked_by,
                locked_at=row.locked_at,
                lease_expires_at=row.lease_expires_at,
                last_error=row.last_error,
                created_at=row.created_at,
                published_at=row.published_at,
                payload_keys=sorted((row.payload or {}).keys()),
            )
            for row in rows
        ]
        payload = OutboxEventListResponse(
            items=items,
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)
