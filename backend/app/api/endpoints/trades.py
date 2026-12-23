"""FastAPI REST endpoints for atomic player-to-player trading (Sprint 7 Module 1)."""

import uuid
from typing import Literal, Optional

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
from app.models.trade import TradeStatus
from app.models.user import User
from app.schemas.common import ApiEnvelope
from app.schemas.trade import (
    CreateTradeRequest,
    TradeListResponse,
    TradeResponseSchema,
)
from app.services.trade_service import TradeService

router = APIRouter()


def get_trade_service() -> TradeService:
    return TradeService()


@router.post(
    "",
    response_model=ApiEnvelope[TradeResponseSchema],
    status_code=status.HTTP_201_CREATED,
    summary="Initiate a player-to-player trade offer",
    description="Creates a PENDING trade offer. Initiator identity is derived strictly from the authenticated JWT.",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def create_trade(
    request: Request,
    body: CreateTradeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TradeService = Depends(get_trade_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        trade = service.create_trade(
            uow=uow,
            initiator_id=current_user.id,
            counterparty_id=body.counterparty_id,
            initiator_item_ids=body.initiator_item_ids,
            counterparty_item_ids=body.counterparty_item_ids,
            initiator_gold=body.initiator_gold,
            counterparty_gold=body.counterparty_gold,
            idempotency_key=body.idempotency_key,
            message=body.message,
        )
        return success_envelope(request, TradeResponseSchema.model_validate(trade))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "",
    response_model=ApiEnvelope[TradeListResponse],
    status_code=status.HTTP_200_OK,
    summary="List trades involving the authenticated hunter",
    responses=standard_error_responses(),
)
def list_trades(
    request: Request,
    trade_status: Optional[TradeStatus] = Query(
        None, alias="status", description="Filter by trade status"
    ),
    role: Literal["all", "initiated", "received"] = Query(
        "all", description="Filter by participant role"
    ),
    page: int = Query(1, ge=1, description="1-indexed page number"),
    page_size: int = Query(20, ge=1, le=100, description="Trades per page (max 100)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TradeService = Depends(get_trade_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        rows, total = service.list_trades(
            uow=uow,
            actor_id=current_user.id,
            status=trade_status,
            role=role,
            offset=offset,
            limit=page_size,
        )
        payload = TradeListResponse(
            items=[TradeResponseSchema.model_validate(row) for row in rows],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{trade_id}",
    response_model=ApiEnvelope[TradeResponseSchema],
    status_code=status.HTTP_200_OK,
    summary="Get a trade offer by ID",
    responses=standard_error_responses(),
)
def get_trade(
    request: Request,
    trade_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TradeService = Depends(get_trade_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        trade = service.get_trade(uow=uow, trade_id=trade_id, actor_id=current_user.id)
        return success_envelope(request, TradeResponseSchema.model_validate(trade))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{trade_id}/accept",
    response_model=ApiEnvelope[TradeResponseSchema],
    status_code=status.HTTP_200_OK,
    summary="Accept and atomically execute a PENDING trade",
    description="Counterparty-only. Locks the trade, both profiles, and all items atomically with deadlock-free ordering.",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def accept_trade(
    request: Request,
    trade_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TradeService = Depends(get_trade_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        trade = service.accept_trade(
            uow=uow, trade_id=trade_id, actor_id=current_user.id
        )
        return success_envelope(request, TradeResponseSchema.model_validate(trade))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{trade_id}/reject",
    response_model=ApiEnvelope[TradeResponseSchema],
    status_code=status.HTTP_200_OK,
    summary="Reject a PENDING trade offer",
    description="Counterparty-only.",
    responses=standard_error_responses(),
)
def reject_trade(
    request: Request,
    trade_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TradeService = Depends(get_trade_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        trade = service.reject_trade(
            uow=uow, trade_id=trade_id, actor_id=current_user.id
        )
        return success_envelope(request, TradeResponseSchema.model_validate(trade))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{trade_id}/cancel",
    response_model=ApiEnvelope[TradeResponseSchema],
    status_code=status.HTTP_200_OK,
    summary="Cancel a PENDING trade offer",
    description="Allowed for either the initiator or the counterparty.",
    responses=standard_error_responses(),
)
def cancel_trade(
    request: Request,
    trade_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: TradeService = Depends(get_trade_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        trade = service.cancel_trade(
            uow=uow, trade_id=trade_id, actor_id=current_user.id
        )
        return success_envelope(request, TradeResponseSchema.model_validate(trade))
    except Exception as exc:
        return map_domain_exception(request, exc)
