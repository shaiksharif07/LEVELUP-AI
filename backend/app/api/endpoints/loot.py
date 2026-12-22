"""FastAPI REST endpoints for server-authoritative Loot rolls, claims, and history."""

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
from app.models.user import User
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.loot_repository import SQLAlchemyLootRepository
from app.schemas.common import ApiEnvelope
from app.schemas.loot import (
    LootClaimRequest,
    LootClaimResponse,
    LootHistoryEntrySchema,
    LootHistoryResponse,
    LootRollRequest,
    LootRollResponse,
)
from app.services.loot_service import LootService

router = APIRouter()


def get_loot_service() -> LootService:
    return LootService(
        loot_repository=SQLAlchemyLootRepository(),
        equipment_repository=SQLAlchemyEquipmentRepository(),
    )


@router.post(
    "/roll",
    response_model=ApiEnvelope[LootRollResponse],
    status_code=status.HTTP_200_OK,
    summary="Perform a server-side loot table roll preview",
    description="Rolls a trusted server-side loot table using the hunter's verified rank and streak. Clients cannot supply rewards or probabilities.",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def roll_loot(
    request: Request,
    body: LootRollRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    loot_service: LootService = Depends(get_loot_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        result = loot_service.roll_loot(
            uow=uow,
            user_id=current_user.id,
            loot_table_id=body.loot_table_id,
            source=body.source,
        )
        return success_envelope(request, result)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/claim",
    response_model=ApiEnvelope[LootClaimResponse],
    status_code=status.HTTP_200_OK,
    summary="Atomically and idempotently claim loot rewards",
    description="Grants server-rolled loot into the authenticated hunter's inventory using an idempotency key to prevent duplicate claims.",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def claim_loot(
    request: Request,
    body: LootClaimRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    loot_service: LootService = Depends(get_loot_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        result = loot_service.claim_loot(
            uow=uow,
            user_id=current_user.id,
            loot_table_id=body.loot_table_id,
            idempotency_key=body.idempotency_key,
            source=body.source,
        )
        return success_envelope(request, result)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/history",
    response_model=ApiEnvelope[LootHistoryResponse],
    status_code=status.HTTP_200_OK,
    summary="Retrieve player loot acquisition history",
    responses=standard_error_responses(),
)
def get_loot_history(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    loot_service: LootService = Depends(get_loot_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        items, total = loot_service.get_loot_history(
            uow=uow, user_id=current_user.id, page=page, page_size=page_size
        )
        payload = LootHistoryResponse(
            items=[LootHistoryEntrySchema.model_validate(item) for item in items],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)
