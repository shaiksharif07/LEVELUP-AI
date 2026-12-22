"""FastAPI REST endpoints for Inventory Containers and item transfers."""

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.responses import (
    build_pagination,
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.inventory import InventoryContainer
from app.models.item import ContainerType
from app.models.user import User
from app.schemas.common import ApiEnvelope
from app.schemas.container import (
    ContainerCreateRequest,
    ContainerItemsResponse,
    ContainerMoveItemRequest,
    ContainerMoveItemResponse,
    ContainerResponse,
)
from app.schemas.inventory import InventoryItemResponseSchema
from app.services.inventory_command_service import InventoryCommandService
from app.services.inventory_query_service import InventoryQueryService

router = APIRouter()


def get_inventory_command_service() -> InventoryCommandService:
    return InventoryCommandService()


def get_inventory_query_service() -> InventoryQueryService:
    return InventoryQueryService()


def _serialize_container(container: InventoryContainer, item_count: Optional[int] = None) -> ContainerResponse:
    if item_count is None:
        item_count = len([i for i in container.items if i.deleted_at is None]) if container.items else 0
    return ContainerResponse(
        id=container.id,
        owner_id=container.owner_id,
        name=container.name,
        container_type=container.container_type,
        visibility=container.visibility,
        slot_capacity=container.slot_capacity,
        weight_capacity=container.weight_capacity,
        current_weight=container.current_weight,
        max_weight=container.max_weight,
        item_capacity=container.item_capacity,
        item_count=item_count,
        created_at=container.created_at,
        updated_at=container.updated_at,
    )


@router.get(
    "",
    response_model=ApiEnvelope[List[ContainerResponse]],
    status_code=status.HTTP_200_OK,
    summary="List player inventory containers",
    responses=standard_error_responses(),
)
def list_containers(
    request: Request,
    container_type: Optional[ContainerType] = Query(None, description="Filter by container type"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        containers = query_service.list_containers(
            uow=uow, user_id=current_user.id, container_type=container_type
        )
        return success_envelope(request, [_serialize_container(c) for c in containers])
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "",
    response_model=ApiEnvelope[ContainerResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create an inventory container",
    responses=standard_error_responses(),
)
def create_container(
    request: Request,
    body: ContainerCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        container = command_service.create_container(
            uow=uow,
            user_id=current_user.id,
            name=body.name,
            container_type=body.container_type,
            visibility=body.visibility,
            slot_capacity=body.slot_capacity,
            weight_capacity=body.weight_capacity,
        )
        return success_envelope(request, _serialize_container(container, item_count=0))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{container_id}",
    response_model=ApiEnvelope[ContainerResponse],
    status_code=status.HTTP_200_OK,
    summary="Get container details",
    responses=standard_error_responses(),
)
def get_container(
    request: Request,
    container_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        container = query_service.get_container_by_id(
            uow=uow, user_id=current_user.id, container_id=container_id
        )
        return success_envelope(request, _serialize_container(container))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{container_id}/items",
    response_model=ApiEnvelope[ContainerItemsResponse],
    status_code=status.HTTP_200_OK,
    summary="List items stored in a container",
    responses=standard_error_responses(),
)
def list_container_items(
    request: Request,
    container_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        container, items = query_service.list_container_items(
            uow=uow, user_id=current_user.id, container_id=container_id
        )
        total = len(items)
        start = (page - 1) * page_size
        page_items = items[start : start + page_size]
        payload = ContainerItemsResponse(
            container=_serialize_container(container, item_count=total),
            items=[InventoryItemResponseSchema.model_validate(item) for item in page_items],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{container_id}/move",
    response_model=ApiEnvelope[ContainerMoveItemResponse],
    status_code=status.HTTP_200_OK,
    summary="Move an owned item into a container",
    responses=standard_error_responses(),
)
def move_item_to_container(
    request: Request,
    container_id: uuid.UUID,
    body: ContainerMoveItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        moved_item, source_container_id = command_service.move_item_to_container(
            uow=uow,
            user_id=current_user.id,
            item_id=body.item_id,
            target_container_id=container_id,
        )
        payload = ContainerMoveItemResponse(
            item=InventoryItemResponseSchema.model_validate(moved_item),
            source_container_id=source_container_id,
            target_container_id=container_id,
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)
