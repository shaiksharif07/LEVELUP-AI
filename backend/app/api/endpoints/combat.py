"""FastAPI REST endpoints for server-authoritative Combat & Enemy Encounters (Sprint 8 Module 1)."""

import uuid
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
from app.models.combat import EncounterStatus, EnemyType
from app.models.user import User, UserRole
from app.schemas.combat import (
    CombatEncounterListResponse,
    CombatEncounterSchema,
    CombatTurnResponse,
    CreateEnemyRequest,
    EnemyListResponse,
    EnemySchema,
    StartEncounterRequest,
    SubmitCombatActionRequest,
)
from app.schemas.common import ApiEnvelope
from app.services.combat_service import CombatService

router = APIRouter()


def get_combat_service() -> CombatService:
    return CombatService()


@router.get(
    "/enemies",
    response_model=ApiEnvelope[EnemyListResponse],
    status_code=status.HTTP_200_OK,
    summary="List active enemy definitions",
    responses=standard_error_responses(),
)
def list_enemies(
    request: Request,
    is_boss: Optional[bool] = Query(None),
    enemy_type: Optional[EnemyType] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_enemies(
            uow,
            is_boss=is_boss,
            enemy_type=enemy_type,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            EnemyListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/enemies",
    response_model=ApiEnvelope[EnemySchema],
    status_code=status.HTTP_201_CREATED,
    summary="Create an enemy definition (ADMIN only)",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def create_enemy(
    request: Request,
    body: CreateEnemyRequest,
    admin_user: User = Depends(RequireRole([UserRole.ADMIN])),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(request, service.create_enemy(uow, body))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/enemies/{enemy_id}",
    response_model=ApiEnvelope[EnemySchema],
    status_code=status.HTTP_200_OK,
    summary="Get enemy definition details",
    responses=standard_error_responses(),
)
def get_enemy(
    request: Request,
    enemy_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(request, service.get_enemy(uow, enemy_id))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/encounters",
    response_model=ApiEnvelope[CombatEncounterSchema],
    status_code=status.HTTP_201_CREATED,
    summary="Start a server-authoritative combat encounter",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def start_encounter(
    request: Request,
    body: StartEncounterRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        enc = service.start_encounter(
            uow=uow,
            hunter_id=current_user.id,
            enemy_id=body.enemy_id,
            dungeon_raid_id=body.dungeon_raid_id,
            duration_minutes=body.duration_minutes,
        )
        return success_envelope(request, enc)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/encounters",
    response_model=ApiEnvelope[CombatEncounterListResponse],
    status_code=status.HTTP_200_OK,
    summary="List authenticated hunter's combat encounters",
    responses=standard_error_responses(),
)
def list_encounters(
    request: Request,
    enc_status: Optional[EncounterStatus] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_encounters(
            uow=uow,
            hunter_id=current_user.id,
            status=enc_status,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            CombatEncounterListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/encounters/{encounter_id}",
    response_model=ApiEnvelope[CombatEncounterSchema],
    status_code=status.HTTP_200_OK,
    summary="Get encounter state and turn-by-turn action history",
    responses=standard_error_responses(),
)
def get_encounter(
    request: Request,
    encounter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request, service.get_encounter(uow, current_user.id, encounter_id)
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/encounters/{encounter_id}/actions",
    response_model=ApiEnvelope[CombatTurnResponse],
    status_code=status.HTTP_200_OK,
    summary="Execute a server-authoritative combat action",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def submit_combat_action(
    request: Request,
    encounter_id: uuid.UUID,
    body: SubmitCombatActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        res = service.submit_action(
            uow=uow,
            hunter_id=current_user.id,
            encounter_id=encounter_id,
            action_type=body.action_type,
            skill_id=body.skill_id,
            idempotency_key=body.idempotency_key,
        )
        return success_envelope(request, res)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/encounters/{encounter_id}/cancel",
    response_model=ApiEnvelope[CombatEncounterSchema],
    status_code=status.HTTP_200_OK,
    summary="Cancel an active combat encounter",
    responses=standard_error_responses(),
)
def cancel_encounter(
    request: Request,
    encounter_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: CombatService = Depends(get_combat_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request, service.cancel_encounter(uow, current_user.id, encounter_id)
        )
    except Exception as exc:
        return map_domain_exception(request, exc)
