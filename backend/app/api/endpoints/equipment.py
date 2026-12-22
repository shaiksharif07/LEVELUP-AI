"""FastAPI endpoints for Equipment loadout management, swapping, stats, and consumables."""

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.responses import (
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.exceptions import AppException
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.user import ItemType, User
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.schemas.common import ApiEnvelope
from app.schemas.equipment import (
    ConsumableUsageResultSchema,
    EquipmentStatsResponse,
    EquippedLoadoutResponse,
    EquipRequest,
    InventoryItemSchema,
    LoadoutCreateRequest,
    LoadoutResponse,
    LoadoutUpdateRequest,
    SwapEquipmentRequest,
    SwapEquipmentResponse,
    UnequipRequest,
    UseConsumableRequest,
)
from app.services.equipment_service import (
    EquipmentCommandService,
    EquipmentQueryService,
)

router = APIRouter()


def get_equipment_command_service() -> EquipmentCommandService:
    return EquipmentCommandService(equipment_repository=SQLAlchemyEquipmentRepository())


def get_equipment_query_service() -> EquipmentQueryService:
    return EquipmentQueryService(equipment_repository=SQLAlchemyEquipmentRepository())


# -----------------------------------------------------------------------------
# Sprint 6 Module 6 Standardized Equipment Endpoints
# -----------------------------------------------------------------------------


@router.get(
    "",
    response_model=ApiEnvelope[EquippedLoadoutResponse],
    status_code=status.HTTP_200_OK,
    summary="Retrieve active equipped gear",
    responses=standard_error_responses(),
)
def get_equipment_overview(
    request: Request,
    loadout_id: Optional[uuid.UUID] = Query(None, description="Optional named loadout ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: EquipmentQueryService = Depends(get_equipment_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        loadout = query_service.get_equipped_loadout(
            uow=uow, user_id=current_user.id, loadout_id=loadout_id
        )
        return success_envelope(request, loadout)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/loadouts",
    response_model=ApiEnvelope[List[LoadoutResponse]],
    status_code=status.HTTP_200_OK,
    summary="List all named equipment loadouts",
    responses=standard_error_responses(),
)
def list_loadouts(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: EquipmentQueryService = Depends(get_equipment_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        loadouts = query_service.list_loadouts(uow=uow, user_id=current_user.id)
        return success_envelope(request, loadouts)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/loadouts",
    response_model=ApiEnvelope[LoadoutResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a named equipment loadout",
    responses=standard_error_responses(),
)
def create_loadout(
    request: Request,
    body: LoadoutCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: EquipmentCommandService = Depends(get_equipment_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        loadout = command_service.create_loadout(
            uow=uow,
            user_id=current_user.id,
            name=body.name,
            is_default=body.is_default,
        )
        payload = LoadoutResponse(
            id=loadout.id,
            user_id=loadout.user_id,
            name=loadout.name,
            is_default=loadout.is_default,
            equipped_items=[],
            total_equipment_power=0,
            created_at=loadout.created_at,
            updated_at=loadout.updated_at,
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.put(
    "/loadouts/{loadout_id}",
    response_model=ApiEnvelope[LoadoutResponse],
    status_code=status.HTTP_200_OK,
    summary="Update a named equipment loadout",
    responses=standard_error_responses(),
)
def update_loadout(
    request: Request,
    loadout_id: uuid.UUID,
    body: LoadoutUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: EquipmentCommandService = Depends(get_equipment_command_service),
    query_service: EquipmentQueryService = Depends(get_equipment_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        loadout = command_service.update_loadout(
            uow=uow,
            user_id=current_user.id,
            loadout_id=loadout_id,
            name=body.name,
            is_default=body.is_default,
        )
        equipped = query_service.get_equipped_loadout(
            uow=uow, user_id=current_user.id, loadout_id=loadout.id
        )
        payload = LoadoutResponse(
            id=loadout.id,
            user_id=loadout.user_id,
            name=loadout.name,
            is_default=loadout.is_default,
            equipped_items=equipped.equipped_items,
            total_equipment_power=equipped.total_equipment_power,
            created_at=loadout.created_at,
            updated_at=loadout.updated_at,
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/swap",
    response_model=ApiEnvelope[SwapEquipmentResponse],
    status_code=status.HTTP_200_OK,
    summary="Atomically swap an item into an equipment slot",
    responses=standard_error_responses(),
)
def swap_equipment(
    request: Request,
    body: SwapEquipmentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: EquipmentCommandService = Depends(get_equipment_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        result = command_service.swap_equipment(
            uow=uow,
            user_id=current_user.id,
            item_id=body.inventory_item_id,
            slot=body.slot,
            loadout_id=body.loadout_id,
        )
        return success_envelope(request, result)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/stats",
    response_model=ApiEnvelope[EquipmentStatsResponse],
    status_code=status.HTTP_200_OK,
    summary="Retrieve cumulative equipment stats and durability multipliers",
    responses=standard_error_responses(),
)
def get_equipment_stats(
    request: Request,
    loadout_id: Optional[uuid.UUID] = Query(None, description="Optional named loadout ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: EquipmentQueryService = Depends(get_equipment_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        stats = query_service.get_equipment_stats(
            uow=uow, user_id=current_user.id, loadout_id=loadout_id
        )
        return success_envelope(request, stats)
    except Exception as exc:
        return map_domain_exception(request, exc)


# -----------------------------------------------------------------------------
# Release 1 Backward-Compatible Equipment Endpoints
# -----------------------------------------------------------------------------


@router.post(
    "/equip",
    response_model=InventoryItemSchema,
    status_code=status.HTTP_200_OK,
    summary="Equip an item into a loadout slot",
)
def equip_item(
    request: EquipRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: EquipmentCommandService = Depends(get_equipment_command_service),
) -> InventoryItemSchema:
    """Equips an inventory item into a specified equipment slot."""
    uow = SQLAlchemyUnitOfWork(db)
    try:
        item = command_service.equip_item(
            uow=uow,
            user_id=current_user.id,
            item_id=request.inventory_item_id,
            slot=request.slot,
            loadout_id=request.loadout_id,
        )
        return InventoryItemSchema.model_validate(item)
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post(
    "/unequip",
    response_model=InventoryItemSchema,
    status_code=status.HTTP_200_OK,
    summary="Unequip an item from a slot",
)
def unequip_item(
    request: UnequipRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: EquipmentCommandService = Depends(get_equipment_command_service),
) -> InventoryItemSchema:
    """Unequips an item from the specified equipment slot."""
    uow = SQLAlchemyUnitOfWork(db)
    try:
        item = command_service.unequip_item(
            uow=uow,
            user_id=current_user.id,
            slot=request.slot,
            loadout_id=request.loadout_id,
        )
        return InventoryItemSchema.model_validate(item)
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get(
    "/loadout",
    response_model=EquippedLoadoutResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve current equipment loadout and stat bonuses",
)
def get_equipped_loadout(
    loadout_id: Optional[uuid.UUID] = Query(None, description="Optional named loadout ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: EquipmentQueryService = Depends(get_equipment_query_service),
) -> EquippedLoadoutResponse:
    """Retrieves all equipment slots and calculates cumulative stat bonuses."""
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return query_service.get_equipped_loadout(
            uow=uow, user_id=current_user.id, loadout_id=loadout_id
        )
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get(
    "/items",
    response_model=List[InventoryItemSchema],
    status_code=status.HTTP_200_OK,
    summary="List user inventory items",
)
def list_inventory_items(
    item_type: Optional[ItemType] = Query(None, description="Filter items by ItemType"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: EquipmentQueryService = Depends(get_equipment_query_service),
) -> List[InventoryItemSchema]:
    """Retrieves items owned by the current hunter."""
    uow = SQLAlchemyUnitOfWork(db)
    return query_service.list_user_inventory(uow=uow, user_id=current_user.id, item_type=item_type)


@router.post(
    "/consumables/use",
    response_model=ConsumableUsageResultSchema,
    status_code=status.HTTP_200_OK,
    summary="Use a consumable item",
)
def use_consumable(
    request: UseConsumableRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: EquipmentCommandService = Depends(get_equipment_command_service),
) -> ConsumableUsageResultSchema:
    """Consumes a potion or buff item and applies effects."""
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return command_service.use_consumable(
            uow=uow,
            user_id=current_user.id,
            item_id=request.inventory_item_id,
            quantity=request.quantity,
        )
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
