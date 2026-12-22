"""FastAPI REST endpoints for the Item Catalog."""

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
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.equipment import EquipmentSlot, Rarity
from app.models.item import ItemCategory
from app.models.user import HunterRank, User
from app.schemas.common import ApiEnvelope
from app.schemas.item import ItemCatalogListResponse, ItemTemplateResponse
from app.services.inventory_query_service import InventoryQueryService

router = APIRouter()


def get_inventory_query_service() -> InventoryQueryService:
    return InventoryQueryService()


@router.get(
    "",
    response_model=ApiEnvelope[ItemCatalogListResponse],
    status_code=status.HTTP_200_OK,
    summary="List item catalog templates",
    description="Retrieve paginated item templates with optional category, rarity, slot, rank, and name search filters.",
    responses=standard_error_responses(),
)
def list_items(
    request: Request,
    category: Optional[ItemCategory] = Query(None, description="Filter by item category"),
    rarity: Optional[Rarity] = Query(None, description="Filter by rarity tier"),
    slot: Optional[EquipmentSlot] = Query(None, description="Filter by equipment slot"),
    rank_requirement: Optional[HunterRank] = Query(None, description="Filter by minimum hunter rank"),
    search: Optional[str] = Query(None, max_length=100, description="Case-insensitive name search"),
    page: int = Query(1, ge=1, description="1-indexed page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        items, total = query_service.list_item_catalog(
            uow=uow,
            category=category,
            rarity=rarity,
            slot=slot,
            rank_requirement=rank_requirement,
            search=search,
            page=page,
            page_size=page_size,
        )
        payload = ItemCatalogListResponse(
            items=[ItemTemplateResponse.model_validate(item) for item in items],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/category/{category}",
    response_model=ApiEnvelope[ItemCatalogListResponse],
    status_code=status.HTTP_200_OK,
    summary="List item templates by category",
    responses=standard_error_responses(),
)
def list_items_by_category(
    request: Request,
    category: ItemCategory,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        items, total = query_service.list_item_catalog(
            uow=uow, category=category, page=page, page_size=page_size
        )
        payload = ItemCatalogListResponse(
            items=[ItemTemplateResponse.model_validate(item) for item in items],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/rarity/{rarity}",
    response_model=ApiEnvelope[ItemCatalogListResponse],
    status_code=status.HTTP_200_OK,
    summary="List item templates by rarity tier",
    responses=standard_error_responses(),
)
def list_items_by_rarity(
    request: Request,
    rarity: Rarity,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        items, total = query_service.list_item_catalog(
            uow=uow, rarity=rarity, page=page, page_size=page_size
        )
        payload = ItemCatalogListResponse(
            items=[ItemTemplateResponse.model_validate(item) for item in items],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{item_id}",
    response_model=ApiEnvelope[ItemTemplateResponse],
    status_code=status.HTTP_200_OK,
    summary="Get item template details",
    responses=standard_error_responses(),
)
def get_item_template(
    request: Request,
    item_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        template = query_service.get_item_template(uow=uow, template_id=item_id)
        return success_envelope(request, ItemTemplateResponse.model_validate(template))
    except Exception as exc:
        return map_domain_exception(request, exc)
