"""Inventory Query Service handling all read-only queries for hunter inventory."""

import logging
import uuid
from typing import Dict, List, Optional, Any

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.inventory_engine import InventoryEngine
from app.engines.weight_engine import EncumbranceState, WeightEngine
from app.models.item import ItemCategory
from app.models.user import InventoryItem, ItemType
from app.repositories.inventory_repository import SQLAlchemyInventoryRepository

logger = logging.getLogger(__name__)


class InventoryQueryService:
    """CQRS Query Service executing inventory reads, searches, filters, and weight summary calculations."""

    def __init__(
        self,
        inventory_engine: Optional[InventoryEngine] = None,
        weight_engine: Optional[WeightEngine] = None,
    ) -> None:
        self.inventory_engine = inventory_engine or InventoryEngine()
        self.weight_engine = weight_engine or WeightEngine()
        self.repository = SQLAlchemyInventoryRepository()

    def get_inventory(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[InventoryItem]:
        """Fetch active inventory items for a hunter."""
        with uow:
            return self.repository.list_user_inventory(uow, user_id)

    def search_and_filter_inventory(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        category: Optional[ItemCategory] = None,
        item_type: Optional[ItemType] = None,
        search_query: Optional[str] = None,
    ) -> List[InventoryItem]:
        """Filter user's inventory by category, type, or string query."""
        with uow:
            items = self.repository.list_user_inventory(uow, user_id)
            return self.inventory_engine.filter_items(
                items=items, category=category, item_type=item_type, search_query=search_query
            )

    def get_weight_summary(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, max_weight: float = 100.0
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
