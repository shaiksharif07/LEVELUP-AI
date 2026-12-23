"""FastAPI REST endpoints for Inventory management, sorting, stacking, capacity, and weight."""

import uuid
from typing import Literal, Optional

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
from app.models.item import ItemCategory
from app.models.user import ItemType, User, UserRole
from app.repositories.history_repository import HistoryRepository
from app.schemas.common import ApiEnvelope
from app.schemas.inventory import (
    AddItemRequest,
    InventoryCapacityResponse,
    InventoryDeleteResponse,
    InventoryItemResponseSchema,
    InventoryListResponse,
    InventoryRepairResponse,
    InventorySplitResponse,
    InventoryToggleResponse,
    MergeStacksRequest,
    RepairHistoryItemSchema,
    RepairHistoryListResponse,
    RepairItemRequest,
    SplitStackRequest,
    TradeHistoryItemSchema,
    TradeHistoryListResponse,
    WeightSummaryResponse,
)
from app.services.inventory_command_service import InventoryCommandService
from app.services.inventory_query_service import InventoryQueryService

router = APIRouter()


def get_inventory_command_service() -> InventoryCommandService:
    return InventoryCommandService()


def get_inventory_query_service() -> InventoryQueryService:
    return InventoryQueryService()


@router.get(
    "",
    response_model=ApiEnvelope[InventoryListResponse],
    status_code=status.HTTP_200_OK,
    summary="List player inventory items",
    description="Retrieve paginated inventory items owned by the authenticated hunter with optional filtering.",
    responses=standard_error_responses(),
)
def get_inventory(
    request: Request,
    category: Optional[ItemCategory] = Query(None, description="Filter by item category"),
    item_type: Optional[ItemType] = Query(None, description="Filter by item type"),
    rarity: Optional[str] = Query(None, max_length=50, description="Filter by rarity label"),
    container_id: Optional[uuid.UUID] = Query(None, description="Filter by container UUID"),
    is_equipped: Optional[bool] = Query(None, description="Filter by equipped state"),
    is_favorite: Optional[bool] = Query(None, description="Filter by favorite state"),
    search: Optional[str] = Query(None, max_length=100, description="Case-insensitive item name query"),
    page: int = Query(1, ge=1, description="1-indexed page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        items = query_service.search_and_filter_inventory(
            uow=uow,
            user_id=current_user.id,
            category=category,
            item_type=item_type,
            search_query=search,
            rarity=rarity,
            container_id=container_id,
            is_equipped=is_equipped,
            is_favorite=is_favorite,
        )
        total = len(items)
        start = (page - 1) * page_size
        page_items = items[start : start + page_size]
        payload = InventoryListResponse(
            items=[InventoryItemResponseSchema.model_validate(item) for item in page_items],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/capacity",
    response_model=ApiEnvelope[InventoryCapacityResponse],
    status_code=status.HTTP_200_OK,
    summary="Get inventory slot capacity summary",
    responses=standard_error_responses(),
)
def get_inventory_capacity(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        summary = query_service.get_capacity_summary(uow=uow, user_id=current_user.id)
        return success_envelope(request, InventoryCapacityResponse.model_validate(summary))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/weight",
    response_model=ApiEnvelope[WeightSummaryResponse],
    status_code=status.HTTP_200_OK,
    summary="Get inventory weight and encumbrance summary",
    responses=standard_error_responses(),
)
def get_inventory_weight(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        summary = query_service.get_weight_summary(uow=uow, user_id=current_user.id)
        return success_envelope(request, WeightSummaryResponse.model_validate(summary))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/history/repairs",
    response_model=ApiEnvelope[RepairHistoryListResponse],
    status_code=status.HTTP_200_OK,
    summary="List player durability repair history",
    description="Retrieve paginated repair audit records belonging to the authenticated hunter.",
    responses=standard_error_responses(),
)
def get_repair_history(
    request: Request,
    item_id: Optional[uuid.UUID] = Query(None, description="Filter by inventory item UUID"),
    page: int = Query(1, ge=1, description="1-indexed page number"),
    page_size: int = Query(20, ge=1, le=100, description="Records per page (max 100)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        rows, total = HistoryRepository().list_repair_history(
            uow=uow,
            user_id=current_user.id,
            item_id=item_id,
            offset=offset,
            limit=page_size,
        )
        payload = RepairHistoryListResponse(
            items=[RepairHistoryItemSchema.model_validate(row) for row in rows],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/history/trades",
    response_model=ApiEnvelope[TradeHistoryListResponse],
    status_code=status.HTTP_200_OK,
    summary="List player trade history",
    description="Retrieve paginated trade audit records where the authenticated hunter is sender or receiver.",
    responses=standard_error_responses(),
)
def get_trade_history(
    request: Request,
    item_id: Optional[uuid.UUID] = Query(None, description="Filter by inventory item UUID"),
    role: Literal["all", "sent", "received"] = Query(
        "all", description="Filter by trade participation role"
    ),
    page: int = Query(1, ge=1, description="1-indexed page number"),
    page_size: int = Query(20, ge=1, le=100, description="Records per page (max 100)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        rows, total = HistoryRepository().list_trade_history(
            uow=uow,
            user_id=current_user.id,
            item_id=item_id,
            role=role,
            offset=offset,
            limit=page_size,
        )
        payload = TradeHistoryListResponse(
            items=[TradeHistoryItemSchema.model_validate(row) for row in rows],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/search",
    response_model=ApiEnvelope[InventoryListResponse],
    status_code=status.HTTP_200_OK,
    summary="Search player inventory items",
    responses=standard_error_responses(),
)
def search_inventory(
    request: Request,
    q: Optional[str] = Query(None, max_length=100, description="Search keyword"),
    category: Optional[ItemCategory] = Query(None),
    item_type: Optional[ItemType] = Query(None),
    rarity: Optional[str] = Query(None, max_length=50),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        items = query_service.search_and_filter_inventory(
            uow=uow,
            user_id=current_user.id,
            category=category,
            item_type=item_type,
            search_query=q,
            rarity=rarity,
        )
        total = len(items)
        start = (page - 1) * page_size
        page_items = items[start : start + page_size]
        payload = InventoryListResponse(
            items=[InventoryItemResponseSchema.model_validate(item) for item in page_items],
            pagination=build_pagination(total=total, page=page, page_size=page_size),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/items",
    response_model=ApiEnvelope[InventoryItemResponseSchema],
    status_code=status.HTTP_201_CREATED,
    summary="Admin-only: grant a new item into inventory",
    description="Restricted to ADMIN role. Ordinary players must acquire items through trusted server-side workflows (quests, dungeons, loot claims).",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def add_inventory_item(
    request: Request,
    body: AddItemRequest,
    current_user: User = Depends(RequireRole([UserRole.ADMIN])),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        item = command_service.add_item(
            uow=uow,
            user_id=current_user.id,
            item_name=body.item_name,
            item_type=body.item_type,
            category=body.category,
            quantity=body.quantity,
            rarity=body.rarity,
            weight=body.weight,
            power_bonus=body.power_bonus,
            is_stackable=body.is_stackable,
            properties=body.properties,
            container_id=body.container_id,
        )
        return success_envelope(request, InventoryItemResponseSchema.model_validate(item))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/items/merge",
    response_model=ApiEnvelope[InventoryItemResponseSchema],
    status_code=status.HTTP_200_OK,
    summary="Merge two compatible item stacks",
    responses=standard_error_responses(),
)
def merge_stacks(
    request: Request,
    body: MergeStacksRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        merged_item = command_service.merge_stacks(
            uow=uow,
            user_id=current_user.id,
            source_item_id=body.source_item_id,
            target_item_id=body.target_item_id,
        )
        return success_envelope(request, InventoryItemResponseSchema.model_validate(merged_item))
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.delete(
    "/items/{item_id}",
    response_model=ApiEnvelope[InventoryDeleteResponse],
    status_code=status.HTTP_200_OK,
    summary="Remove or delete an item from inventory",
    responses=standard_error_responses(),
)
def delete_inventory_item(
    request: Request,
    item_id: uuid.UUID,
    quantity: Optional[int] = Query(None, ge=1, description="Quantity to remove (omit to delete full stack)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        item = command_service.remove_item(
            uow=uow,
            user_id=current_user.id,
            item_id=item_id,
            quantity=quantity,
        )
        remaining = max(0, item.quantity)
        payload = InventoryDeleteResponse(
            item_id=item.id,
            deleted=remaining == 0,
            remaining_quantity=remaining,
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/items/{item_id}/split",
    response_model=ApiEnvelope[InventorySplitResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Split a stackable item into two stacks",
    responses=standard_error_responses(),
)
def split_stack(
    request: Request,
    item_id: uuid.UUID,
    body: SplitStackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        source_item, new_stack = command_service.split_stack(
            uow=uow,
            user_id=current_user.id,
            source_item_id=item_id,
            split_quantity=body.split_quantity,
        )
        payload = InventorySplitResponse(
            source_item=InventoryItemResponseSchema.model_validate(source_item),
            new_stack=InventoryItemResponseSchema.model_validate(new_stack),
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/items/{item_id}/repair",
    response_model=ApiEnvelope[InventoryRepairResponse],
    status_code=status.HTTP_200_OK,
    summary="Repair item durability",
    responses=standard_error_responses(),
)
def repair_item(
    request: Request,
    item_id: uuid.UUID,
    body: RepairItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        repaired_item, repaired_points = command_service.repair_item(
            uow=uow,
            user_id=current_user.id,
            item_id=item_id,
            cost_paid=body.cost_paid,
            idempotency_key=body.idempotency_key,
        )
        payload = InventoryRepairResponse(
            item=InventoryItemResponseSchema.model_validate(repaired_item),
            cost_paid=body.cost_paid,
            repaired_points=repaired_points,
        )
        return success_envelope(request, payload)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/items/{item_id}/favorite",
    response_model=ApiEnvelope[InventoryToggleResponse],
    status_code=status.HTTP_200_OK,
    summary="Toggle favorite status on an inventory item",
    responses=standard_error_responses(),
)
def toggle_favorite(
    request: Request,
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        value = command_service.toggle_favorite(uow=uow, user_id=current_user.id, item_id=item_id)
        return success_envelope(
            request, InventoryToggleResponse(item_id=item_id, field="is_favorite", value=value)
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/items/{item_id}/lock",
    response_model=ApiEnvelope[InventoryToggleResponse],
    status_code=status.HTTP_200_OK,
    summary="Toggle lock status on an inventory item",
    responses=standard_error_responses(),
)
def toggle_lock(
    request: Request,
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    command_service: InventoryCommandService = Depends(get_inventory_command_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        value = command_service.toggle_lock(uow=uow, user_id=current_user.id, item_id=item_id)
        return success_envelope(
            request, InventoryToggleResponse(item_id=item_id, field="is_locked", value=value)
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{item_id}",
    response_model=ApiEnvelope[InventoryItemResponseSchema],
    status_code=status.HTTP_200_OK,
    summary="Get single inventory item details",
    responses=standard_error_responses(),
)
def get_inventory_item(
    request: Request,
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    query_service: InventoryQueryService = Depends(get_inventory_query_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        item = query_service.get_item_by_id(uow=uow, user_id=current_user.id, item_id=item_id)
        return success_envelope(request, InventoryItemResponseSchema.model_validate(item))
    except Exception as exc:
        return map_domain_exception(request, exc)
