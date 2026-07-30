"""FastAPI endpoints for Equipment loadout management, inventory querying, and consumable usage."""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.user import ItemType, User
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.schemas.equipment import (
    ConsumableUsageResultSchema,
    EquipRequest,
    EquippedLoadoutResponse,
    InventoryItemSchema,
    UnequipRequest,
    UseConsumableRequest,
)
from app.services.equipment_service import EquipmentCommandService, EquipmentQueryService

router = APIRouter()


def get_equipment_command_service() -> EquipmentCommandService:
    return EquipmentCommandService(equipment_repository=SQLAlchemyEquipmentRepository())


def get_equipment_query_service() -> EquipmentQueryService:
    return EquipmentQueryService(equipment_repository=SQLAlchemyEquipmentRepository())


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
        )
        return InventoryItemSchema.model_validate(item)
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
        )
        return InventoryItemSchema.model_validate(item)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get(
    "/loadout",
    response_model=EquippedLoadoutResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve current equipment loadout and stat bonuses",
)
def get_equipped_loadout(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: EquipmentQueryService = Depends(get_equipment_query_service),
) -> EquippedLoadoutResponse:
    """Retrieves all equipment slots and calculates cumulative stat bonuses."""
    uow = SQLAlchemyUnitOfWork(db)
    return query_service.get_equipped_loadout(uow=uow, user_id=current_user.id)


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
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
