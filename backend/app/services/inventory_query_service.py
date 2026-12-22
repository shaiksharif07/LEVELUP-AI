"""Inventory Query Service handling all read-only queries for items, inventory, and containers."""

import logging
import uuid
from typing import Any, Dict, List, Optional, Tuple

from app.core.exceptions import ForbiddenException, NotFoundException
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.inventory_engine import InventoryEngine
from app.engines.weight_engine import EncumbranceState, WeightEngine
from app.models.equipment import EquipmentSlot, ItemTemplate, Rarity
from app.models.inventory import InventoryContainer
from app.models.item import ContainerType, ContainerVisibility, ItemCategory
from app.models.user import HunterRank, InventoryItem, ItemType
from app.repositories.container_repository import (
    ContainerRepository,
    SQLAlchemyContainerRepository,
)
from app.repositories.inventory_repository import SQLAlchemyInventoryRepository
from app.repositories.item_repository import ItemRepository, SQLAlchemyItemRepository

logger = logging.getLogger(__name__)


class InventoryQueryService:
    """CQRS Query Service executing inventory, container, and catalog reads."""

    DEFAULT_MAX_SLOTS = 100
    DEFAULT_MAX_WEIGHT = 100.0

    def __init__(
        self,
        inventory_engine: Optional[InventoryEngine] = None,
        weight_engine: Optional[WeightEngine] = None,
        container_repository: Optional[ContainerRepository] = None,
        item_repository: Optional[ItemRepository] = None,
    ) -> None:
        self.inventory_engine = inventory_engine or InventoryEngine()
        self.weight_engine = weight_engine or WeightEngine()
        self.repository = SQLAlchemyInventoryRepository()
        self.container_repository = container_repository or SQLAlchemyContainerRepository()
        self.item_repository = item_repository or SQLAlchemyItemRepository()

    def get_inventory(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[InventoryItem]:
        """Fetch active inventory items for a hunter."""
        with uow:
            return self.repository.list_user_inventory(uow, user_id)

    def get_item_by_id(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_id: uuid.UUID
    ) -> InventoryItem:
        """Fetch a single inventory item after verifying ownership."""
        with uow:
            item = self.repository.get_by_id(uow, item_id)
            if not item:
                raise NotFoundException("Item not found in inventory.", code="ITEM_NOT_FOUND")
            if item.user_id != user_id:
                raise ForbiddenException("You do not have permission to access this item.", code="FORBIDDEN")
            return item

    def search_and_filter_inventory(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        category: Optional[ItemCategory] = None,
        item_type: Optional[ItemType] = None,
        search_query: Optional[str] = None,
        rarity: Optional[str] = None,
        container_id: Optional[uuid.UUID] = None,
        is_equipped: Optional[bool] = None,
        is_favorite: Optional[bool] = None,
    ) -> List[InventoryItem]:
        """Filter user's inventory by category, type, rarity, container, flags, or query."""
        with uow:
            items = self.repository.list_user_inventory(
                uow,
                user_id,
                container_id=container_id,
                category=category,
                item_type=item_type,
                is_equipped=is_equipped,
                is_favorite=is_favorite,
            )
            filtered = self.inventory_engine.filter_items(
                items=items, category=category, item_type=item_type, search_query=search_query
            )
            if rarity:
                rarity_norm = rarity.lower()
                filtered = [i for i in filtered if i.rarity.lower() == rarity_norm]
            return filtered

    def get_capacity_summary(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, max_slots: int = DEFAULT_MAX_SLOTS
    ) -> Dict[str, Any]:
        """Calculate slot capacity utilization for the hunter's inventory."""
        with uow:
            items = self.repository.list_user_inventory(uow, user_id)
            used_slots = len(items)
            available = max(0, max_slots - used_slots)
            pct = round((used_slots / max_slots) * 100.0, 2) if max_slots > 0 else 100.0
            return {
                "used_slots": used_slots,
                "max_slots": max_slots,
                "available_slots": available,
                "utilization_percentage": pct,
                "is_full": used_slots >= max_slots,
            }

    def get_weight_summary(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, max_weight: float = DEFAULT_MAX_WEIGHT
    ) -> Dict[str, Any]:
        """Calculate total inventory weight and encumbrance metrics."""
        with uow:
            items = self.repository.list_user_inventory(uow, user_id)
            total_w = self.weight_engine.calculate_total_weight(items)
            eval_res = self.weight_engine.evaluate_encumbrance(total_w, max_weight)
            data = eval_res.data

            return {
                "total_weight": total_w,
                "max_weight": max_weight,
                "weight_percentage": data.weight_percentage if data else 0.0,
                "state": data.state.value if data else EncumbranceState.NORMAL.value,
                "movement_speed_penalty": data.movement_speed_penalty if data else 0.0,
                "combat_speed_penalty": data.combat_speed_penalty if data else 0.0,
            }

    # --- Containers ---

    def list_containers(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        container_type: Optional[ContainerType] = None,
    ) -> List[InventoryContainer]:
        """List all inventory containers owned by the user."""
        with uow:
            return self.container_repository.list_containers_by_owner(
                uow, owner_id=user_id, container_type=container_type
            )

    def get_container_by_id(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, container_id: uuid.UUID
    ) -> InventoryContainer:
        """Retrieve a container enforcing ownership/visibility permissions."""
        with uow:
            container = self.container_repository.get_by_id(uow, container_id)
            if not container:
                raise NotFoundException("Container not found.", code="CONTAINER_NOT_FOUND")
            if container.owner_id != user_id and container.visibility != ContainerVisibility.PUBLIC:
                raise ForbiddenException(
                    "You do not have permission to access this container.", code="CONTAINER_ACCESS_DENIED"
                )
            return container

    def list_container_items(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, container_id: uuid.UUID
    ) -> Tuple[InventoryContainer, List[InventoryItem]]:
        """Retrieve container metadata and its active items with access verification."""
        with uow:
            container = self.container_repository.get_by_id(uow, container_id)
            if not container:
                raise NotFoundException("Container not found.", code="CONTAINER_NOT_FOUND")
            if container.owner_id != user_id and container.visibility != ContainerVisibility.PUBLIC:
                raise ForbiddenException(
                    "You do not have permission to access this container.", code="CONTAINER_ACCESS_DENIED"
                )
            items = self.repository.list_user_inventory(
                uow, user_id=container.owner_id, container_id=container.id
            )
            return container, items

    # --- Item Catalog ---

    def list_item_catalog(
        self,
        uow: AbstractUnitOfWork,
        category: Optional[ItemCategory] = None,
        rarity: Optional[Rarity] = None,
        slot: Optional[EquipmentSlot] = None,
        rank_requirement: Optional[HunterRank] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[ItemTemplate], int]:
        """List paginated catalog item templates with optional filters."""
        offset = (page - 1) * page_size
        with uow:
            items = self.item_repository.list_templates(
                uow=uow,
                category=category,
                rarity=rarity,
                slot=slot,
                rank_requirement=rank_requirement,
                search=search,
                limit=page_size,
                offset=offset,
            )
            total = self.item_repository.count_templates(
                uow=uow,
                category=category,
                rarity=rarity,
                slot=slot,
                rank_requirement=rank_requirement,
                search=search,
            )
            return items, total

    def get_item_template(
        self, uow: AbstractUnitOfWork, template_id: uuid.UUID
    ) -> ItemTemplate:
        """Fetch a single item template from the catalog by UUID."""
        with uow:
            template = self.item_repository.get_by_id(uow, template_id)
            if not template:
                raise NotFoundException("Item template not found.", code="ITEM_TEMPLATE_NOT_FOUND")
            return template
