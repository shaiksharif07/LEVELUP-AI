"""Inventory Command Service handling all state mutation commands for hunter inventory."""

import logging
import uuid
from typing import Any, Dict, Optional

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.durability_engine import DurabilityEngine
from app.engines.inventory_engine import InventoryEngine
from app.engines.stacking_engine import StackingEngine
from app.models.inventory import InventoryContainer
from app.models.item import BoundStatus, ItemCategory
from app.models.user import InventoryItem, ItemType
from app.policies.inventory_capacity_policy import InventoryCapacityPolicy
from app.policies.weight_limit_policy import WeightLimitPolicy
from app.repositories.inventory_repository import SQLAlchemyInventoryRepository

logger = logging.getLogger(__name__)


class InventoryCommandService:
    """CQRS Command Service executing inventory items creation, removals, merges, and state updates."""

    def __init__(
        self,
        inventory_engine: Optional[InventoryEngine] = None,
        stacking_engine: Optional[StackingEngine] = None,
        durability_engine: Optional[DurabilityEngine] = None,
        capacity_policy: Optional[InventoryCapacityPolicy] = None,
        weight_policy: Optional[WeightLimitPolicy] = None,
    ) -> None:
        self.inventory_engine = inventory_engine or InventoryEngine()
        self.stacking_engine = stacking_engine or StackingEngine()
        self.durability_engine = durability_engine or DurabilityEngine()
        self.capacity_policy = capacity_policy or InventoryCapacityPolicy()
        self.weight_policy = weight_policy or WeightLimitPolicy()
        self.repository = SQLAlchemyInventoryRepository()

    def add_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_name: str,
        item_type: ItemType,
        category: ItemCategory = ItemCategory.MATERIAL,
        quantity: int = 1,
        rarity: str = "Common",
        weight: float = 1.0,
        power_bonus: int = 0,
        is_stackable: bool = False,
        properties: Optional[Dict[str, Any]] = None,
        container_id: Optional[uuid.UUID] = None,
    ) -> InventoryItem:
        """Add a new item to user's inventory with capacity and weight checks."""
        with uow:
            items = self.repository.list_user_inventory(uow, user_id)

            # Check capacity if container specified
            if container_id:
                container = uow.db.get(InventoryContainer, container_id)
                if container:
                    cap_decision = self.capacity_policy.evaluate(container, request=1)
                    if not cap_decision.granted:
                        raise ValueError(cap_decision.reason)

                    wt_decision = self.weight_policy.evaluate(container, request=weight * quantity)
                    if not wt_decision.granted:
                        raise ValueError(wt_decision.reason)

            auto_stackable = is_stackable or category in [ItemCategory.CONSUMABLE, ItemCategory.MATERIAL, ItemCategory.QUEST_ITEM] or item_type == ItemType.KEY
            max_stack = properties.get("max_stack_size", 99 if auto_stackable else 1) if properties else (99 if auto_stackable else 1)

            new_item = InventoryItem(
                user_id=user_id,
                container_id=container_id,
                item_name=item_name,
                item_type=item_type,
                category=category,
                quantity=quantity,
                rarity=rarity,
                weight=weight,
                power_bonus=power_bonus,
                is_stackable=auto_stackable,
                max_stack_size=max_stack,
                properties=properties or {},
                bound_status=BoundStatus.UNBOUND,
            )

            res = self.inventory_engine.add_item_to_inventory(items, new_item, capacity=100)
            if not res.success or res.data is None:
                raise ValueError(res.primary_error or "Failed to add item to inventory.")

            self.repository.save(uow, new_item)
            uow.commit()
            return new_item

    def remove_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        quantity: int = 1,
    ) -> InventoryItem:
        """Remove or decrement item quantity from user inventory."""
        with uow:
            item = self.repository.get_by_id(uow, item_id)
            if not item or item.user_id != user_id:
                raise ValueError("Item not found in user inventory.")

            res = self.inventory_engine.remove_item_quantity(item, quantity)
            if not res.success or res.data is None:
                raise ValueError(res.primary_error or "Failed to remove item quantity.")

            if item.quantity <= 0:
                self.repository.delete(uow, item_id)
            else:
                self.repository.save(uow, item)

            uow.commit()
            return item

    def merge_stacks(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        source_item_id: uuid.UUID,
        target_item_id: uuid.UUID,
    ) -> InventoryItem:
        """Merge quantity from source stack into target stack."""
        with uow:
            source = self.repository.get_by_id(uow, source_item_id)
            target = self.repository.get_by_id(uow, target_item_id)

            if not source or source.user_id != user_id or not target or target.user_id != user_id:
                raise ValueError("Source or target item not found in user inventory.")

            res = self.stacking_engine.merge_stacks(source, target)
            if not res.success or res.data is None:
                raise ValueError(res.primary_error or "Cannot merge item stacks.")

            if source.quantity <= 0:
                self.repository.delete(uow, source_item_id)
            else:
                self.repository.save(uow, source)

            self.repository.save(uow, target)
            uow.commit()
            return target

    def split_stack(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        source_item_id: uuid.UUID,
        split_quantity: int,
    ) -> InventoryItem:
        """Split a stack into a new inventory item."""
        with uow:
            source = self.repository.get_by_id(uow, source_item_id)
            if not source or source.user_id != user_id:
                raise ValueError("Source item not found in user inventory.")

            res = self.stacking_engine.split_stack(source, split_quantity)
            if not res.success or res.data is None:
                raise ValueError(res.primary_error or "Cannot split stack.")

            new_item = InventoryItem(
                user_id=user_id,
                container_id=source.container_id,
                item_name=source.item_name,
                item_type=source.item_type,
                category=source.category,
                quantity=split_quantity,
                rarity=source.rarity,
                weight=source.weight,
                power_bonus=source.power_bonus,
                properties=dict(source.properties),
            )

            items = self.repository.list_user_inventory(uow, user_id)
            self.inventory_engine.add_item_to_inventory(items, new_item)

            self.repository.save(uow, source)
            self.repository.save(uow, new_item)
            uow.commit()
            return new_item

    def toggle_favorite(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_id: uuid.UUID
    ) -> bool:
        """Toggle favorite flag on item."""
        with uow:
            item = self.repository.get_by_id(uow, item_id)
            if not item or item.user_id != user_id:
                raise ValueError("Item not found in user inventory.")

            res = self.inventory_engine.toggle_favorite(item)
            self.repository.save(uow, item)
            uow.commit()
            return res.data if res.data is not None else False

    def toggle_lock(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_id: uuid.UUID
    ) -> bool:
        """Toggle lock flag on item."""
        with uow:
            item = self.repository.get_by_id(uow, item_id)
            if not item or item.user_id != user_id:
                raise ValueError("Item not found in user inventory.")

            res = self.inventory_engine.toggle_lock(item)
            self.repository.save(uow, item)
            uow.commit()
            return res.data if res.data is not None else False

    def repair_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        cost_paid: int,
    ) -> InventoryItem:
        """Repair item durability using paid gold."""
        with uow:
            item = self.repository.get_by_id(uow, item_id)
            if not item or item.user_id != user_id:
                raise ValueError("Item not found in user inventory.")

            res = self.durability_engine.repair_item(item, cost_paid=cost_paid)
            if not res.success or res.data is None:
                raise ValueError(res.primary_error or "Failed to repair item.")

            self.repository.save(uow, item)
            uow.commit()
            return item
