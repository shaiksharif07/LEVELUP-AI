"""FastAPI REST endpoints for economy balance, gold ledger history, and admin adjustments."""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import RequireRole, get_current_user, get_db
from app.api.responses import (
    build_pagination,
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.rate_limit import RateLimiter
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.economy import GoldTransactionType
from app.models.user import User, UserRole
from app.schemas.common import ApiEnvelope
from app.schemas.economy import (
    AdminGoldAdjustmentRequest,
    GoldBalanceResponse,
    GoldLedgerEntrySchema,
    GoldLedgerListResponse,
)
from app.services.economy_service import EconomyService

router = APIRouter()


def get_economy_service() -> EconomyService:
    return EconomyService()


@router.get(
    "/balance",
    response_model=ApiEnvelope[GoldBalanceResponse],
    status_code=status.HTTP_200_OK,
    summary="Get authenticated hunter gold balance",
    responses=standard_error_responses(),
)
def get_my_balance(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: EconomyService = Depends(get_economy_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        gold = service.get_balance(uow=uow, user_id=current_user.id)
        return success_envelope(
            request, GoldBalanceResponse(user_id=current_user.id, gold=gold)
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/transactions",
    response_model=ApiEnvelope[GoldLedgerListResponse],
    status_code=status.HTTP_200_OK,
    summary="List authenticated hunter gold ledger transactions",
    description="Strictly scoped to the authenticated hunter; never exposes another player's ledger.",
    responses=standard_error_responses(),
)
def list_my_transactions(
    request: Request,
    transaction_type: Optional[GoldTransactionType] = Query(
        None, description="Filter by ledger transaction type"
    ),
    reason: Optional[str] = Query(
        None, max_length=100, description="Filter by exact transaction reason"
    ),
    page: int = Query(1, ge=1, description="1-indexed page number"),
    page_size: int = Query(20, ge=1, le=100, description="Entries per page (max 100)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: EconomyService = Depends(get_economy_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        rows, total = service.list_transactions(
            uow=uow,
            user_id=current_user.id,
            transaction_type=transaction_type,
            reason=reason,
            offset=offset,
            limit=page_size,
        )
        payload = GoldLedgerListResponse(
            items=[GoldLedgerEntrySchema.model_validate(row) for row in rows],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/admin/adjust",
    response_model=ApiEnvelope[GoldLedgerEntrySchema],
    status_code=status.HTTP_200_OK,
    summary="Admin-only compensating gold balance adjustment",
    description="Requires ADMIN role. Records an immutable ADJUSTMENT ledger entry with optional idempotency key.",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def admin_adjust_gold(
    request: Request,
    body: AdminGoldAdjustmentRequest,
    admin_user: User = Depends(RequireRole([UserRole.ADMIN])),
    db: Session = Depends(get_db),
    service: EconomyService = Depends(get_economy_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        entry = service.admin_adjust_gold(
            uow=uow,
            target_user_id=body.target_user_id,
            admin_id=admin_user.id,
            amount=body.amount,
            direction=body.direction,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
        )
        return success_envelope(request, GoldLedgerEntrySchema.model_validate(entry))
    except Exception as exc:
        return map_domain_exception(request, exc)
