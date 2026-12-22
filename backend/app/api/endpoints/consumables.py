"""FastAPI REST endpoints for Consumable item usage."""

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.responses import (
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.user import User
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.schemas.common import ApiEnvelope
from app.schemas.equipment import (
    ConsumableUsageResultSchema,
    UseConsumableByPathRequest,
)
from app.services.equipment_service import EquipmentCommandService

router = APIRouter()


def get_equipment_command_service() -> EquipmentCommandService:
    return EquipmentCommandService(equipment_repository=SQLAlchemyEquipmentRepository())


@router.post(
    "/{item_id}/use",
    response_model=ApiEnvelope[ConsumableUsageResultSchema],
    status_code=status.HTTP_200_OK,
    summary="Use a consumable item",
    description="Consume a potion or buff item owned by the authenticated hunter and apply its effect.",
    responses=standard_error_responses(),
)
def use_consumable(
    request: Request,
    item_id: uuid.UUID,
    body: UseConsumableByPathRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: EquipmentCommandService = Depends(get_equipment_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        result = command_service.use_consumable(
            uow=uow,
            user_id=current_user.id,
            item_id=item_id,
            quantity=body.quantity,
        )
        return success_envelope(request, result)
    except Exception as exc:
        return map_domain_exception(request, exc)
