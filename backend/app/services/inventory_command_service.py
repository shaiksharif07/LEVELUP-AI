"""Inventory Command Service handling all state mutation commands for hunter inventory and containers."""

import logging
import uuid
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.exc import IntegrityError

from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.durability_engine import DurabilityEngine
from app.engines.inventory_engine import InventoryEngine
from app.engines.stacking_engine import StackingEngine
from app.models.inventory import InventoryContainer
from app.models.item import (
    BoundStatus,
    ContainerType,
    ContainerVisibility,
    ItemCategory,
)
from app.models.user import InventoryItem, ItemType
from app.policies.inventory_capacity_policy import InventoryCapacityPolicy
from app.policies.weight_limit_policy import WeightLimitPolicy
from app.repositories.container_repository import (
    ContainerRepository,
    SQLAlchemyContainerRepository,
)
from app.repositories.inventory_repository import SQLAlchemyInventoryRepository

logger = logging.getLogger(__name__)


class InventoryCommandService:
    """CQRS Command Service executing inventory item and container mutations."""

    def __init__(
        self,
        inventory_engine: Optional[InventoryEngine] = None,
        stacking_engine: Optional[StackingEngine] = None,
        durability_engine: Optional[DurabilityEngine] = None,
        capacity_policy: Optional[InventoryCapacityPolicy] = None,
        weight_policy: Optional[WeightLimitPolicy] = None,
        container_repository: Optional[ContainerRepository] = None,
    ) -> None:
        self.inventory_engine = inventory_engine or InventoryEngine()
        self.stacking_engine = stacking_engine or StackingEngine()
        self.durability_engine = durability_engine or DurabilityEngine()
        self.capacity_policy = capacity_policy or InventoryCapacityPolicy()
        self.weight_policy = weight_policy or WeightLimitPolicy()
        self.repository = SQLAlchemyInventoryRepository()
        self.container_repository = container_repository or SQLAlchemyContainerRepository()

    def _get_owned_item(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_id: uuid.UUID
    ) -> InventoryItem:
        item = self.repository.get_by_id(uow, item_id)
        if not item:
            raise NotFoundException("Item not found in inventory.", code="ITEM_NOT_FOUND")
        if item.user_id != user_id:
            raise ForbiddenException("You do not have permission to access this item.", code="FORBIDDEN")
        return item

    def _get_owned_container(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, container_id: uuid.UUID
    ) -> InventoryContainer:
        container = self.container_repository.get_by_id(uow, container_id)
        if not container:
            raise NotFoundException("Container not found.", code="CONTAINER_NOT_FOUND")
        if container.owner_id != user_id:
            raise ForbiddenException(
                "You do not have permission to access this container.", code="CONTAINER_ACCESS_DENIED"
            )
        return container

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
        """Add a new item to user's inventory with ownership, capacity, and weight checks."""
        if quantity <= 0:
            raise ValidationException("Quantity must be greater than zero.", code="INVALID_QUANTITY")
        if weight < 0:
            raise ValidationException("Weight cannot be negative.", code="INVALID_WEIGHT")

        with uow:
            items = self.repository.list_user_inventory(uow, user_id)

            container: Optional[InventoryContainer] = None
            if container_id:
                container = self._get_owned_container(uow, user_id, container_id)
                cap_decision = self.capacity_policy.evaluate(container, request=1)
                if not cap_decision.granted:
                    raise ConflictException(
                        cap_decision.reason or "Container is full.",
                        code=cap_decision.code or "CONTAINER_FULL",
                    )

                wt_decision = self.weight_policy.evaluate(container, request=weight * quantity)
                if not wt_decision.granted:
                    raise ConflictException(
                        wt_decision.reason or "Weight capacity exceeded.",
                        code=wt_decision.code or "WEIGHT_CAPACITY_EXCEEDED",
                    )

            auto_stackable = (
                is_stackable
                or category in [ItemCategory.CONSUMABLE, ItemCategory.MATERIAL, ItemCategory.QUEST_ITEM]
                or item_type == ItemType.KEY
            )
            max_stack = (
                int(properties.get("max_stack_size", 99 if auto_stackable else 1))
                if properties
                else (99 if auto_stackable else 1)
            )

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
                max_stack_size=max(1, max_stack),
                properties=dict(properties or {}),
                bound_status=BoundStatus.UNBOUND,
            )

            res = self.inventory_engine.add_item_to_inventory(items, new_item, capacity=100)
            if not res.success or res.data is None:
                raise ConflictException(
                    res.primary_error or "Failed to add item to inventory.",
                    code=res.error_code or "INVENTORY_FULL",
                )

            if container:
                container.current_weight = round(container.current_weight + (weight * quantity), 2)
                self.container_repository.save(uow, container)

            self.repository.save(uow, new_item)
            uow.flush()
            uow.refresh(new_item)
            return new_item

    def remove_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        quantity: Optional[int] = 1,
    ) -> InventoryItem:
        """Remove or decrement item quantity from user inventory."""
        with uow:
            item = self._get_owned_item(uow, user_id, item_id)
            qty_to_remove = item.quantity if quantity is None else quantity

            res = self.inventory_engine.remove_item_quantity(item, qty_to_remove)
            if not res.success or res.data is None:
                if res.error_code == "ITEM_LOCKED":
                    raise ConflictException(res.primary_error or "Item is locked.", code="ITEM_LOCKED")
                raise ValidationException(
                    res.primary_error or "Failed to remove item quantity.",
                    code=res.error_code or "INVALID_QUANTITY",
                )

            if item.container_id:
                container = self.container_repository.get_by_id(uow, item.container_id)
                if container:
                    container.current_weight = max(
                        0.0, round(container.current_weight - (item.weight * qty_to_remove), 2)
                    )
                    self.container_repository.save(uow, container)

            if item.quantity <= 0:
                self.repository.delete(uow, item_id)
            else:
                self.repository.save(uow, item)

            uow.flush()
            return item

    def merge_stacks(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        source_item_id: uuid.UUID,
        target_item_id: uuid.UUID,
    ) -> InventoryItem:
        """Merge quantity from source stack into target stack."""
        if source_item_id == target_item_id:
            raise ValidationException("Cannot merge an item stack with itself.", code="SAME_ITEM_MERGE")

        with uow:
            source = self._get_owned_item(uow, user_id, source_item_id)
            target = self._get_owned_item(uow, user_id, target_item_id)

            if source.is_locked or target.is_locked:
                raise ConflictException("Locked items cannot be merged.", code="ITEM_LOCKED")

            res = self.stacking_engine.merge_stacks(source, target)
            if not res.success or res.data is None:
                raise ConflictException(
                    res.primary_error or "Cannot merge item stacks.",
                    code=res.error_code or "CANNOT_STACK",
                )

            if source.quantity <= 0:
                self.repository.delete(uow, source_item_id)
            else:
                self.repository.save(uow, source)

            self.repository.save(uow, target)
            uow.flush()
            return target

    def split_stack(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        source_item_id: uuid.UUID,
        split_quantity: int,
    ) -> Tuple[InventoryItem, InventoryItem]:
        """Split a stack into a new inventory item while preserving stacking metadata."""
        with uow:
            source = self._get_owned_item(uow, user_id, source_item_id)

            if source.is_locked:
                raise ConflictException("Locked items cannot be split.", code="ITEM_LOCKED")

            res = self.stacking_engine.split_stack(source, split_quantity)
            if not res.success or res.data is None:
                raise ValidationException(
                    res.primary_error or "Cannot split stack.",
                    code=res.error_code or "INVALID_SPLIT",
                )

            new_item = InventoryItem(
                user_id=user_id,
                container_id=source.container_id,
                template_id=source.template_id,
                item_name=source.item_name,
                item_type=source.item_type,
                category=source.category,
                quantity=split_quantity,
                rarity=source.rarity,
                weight=source.weight,
                power_bonus=source.power_bonus,
                is_stackable=source.is_stackable,
                max_stack_size=source.max_stack_size,
                bound_status=source.bound_status,
                tradeable=source.tradeable,
                destroyable=source.destroyable,
                droppable=source.droppable,
                sellable=source.sellable,
                current_durability=source.current_durability,
                max_durability=source.max_durability,
                properties=dict(source.properties or {}),
                acquired_source=source.acquired_source,
            )

            items = self.repository.list_user_inventory(uow, user_id)
            add_res = self.inventory_engine.add_item_to_inventory(items, new_item, capacity=100)
            if not add_res.success:
                raise ConflictException(
                    add_res.primary_error or "Inventory is full.",
                    code=add_res.error_code or "INVENTORY_FULL",
                )

            self.repository.save(uow, source)
            self.repository.save(uow, new_item)
            uow.flush()
            uow.refresh(new_item)
            return source, new_item

    def toggle_favorite(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_id: uuid.UUID
    ) -> bool:
        """Toggle favorite flag on item."""
        with uow:
            item = self._get_owned_item(uow, user_id, item_id)
            res = self.inventory_engine.toggle_favorite(item)
            self.repository.save(uow, item)
            uow.flush()
            return res.data if res.data is not None else False

    def toggle_lock(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_id: uuid.UUID
    ) -> bool:
        """Toggle lock flag on item."""
        with uow:
            item = self._get_owned_item(uow, user_id, item_id)
            res = self.inventory_engine.toggle_lock(item)
            self.repository.save(uow, item)
            uow.flush()
            return res.data if res.data is not None else False

    def repair_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        cost_paid: int,
        idempotency_key: Optional[str] = None,
    ) -> Tuple[InventoryItem, int]:
        """Repair item durability, debit server-calculated gold via EconomyService, and log history."""
        ledger_key = (
            f"repair:{user_id}:{idempotency_key}"[:128]
            if idempotency_key
            else None
        )
        try:
            with uow:
                item = self._get_owned_item(uow, user_id, item_id)

                if ledger_key is not None:
                    from app.repositories.economy_repository import EconomyRepository

                    existing = EconomyRepository().get_by_idempotency_key(
                        uow, user_id, ledger_key
                    )
                    if existing is not None:
                        if (
                            existing.reason != "item_repair"
                            or existing.reference_id != str(item.id)
                        ):
                            raise ConflictException(
                                "Idempotency key was already used for a different repair operation.",
                                code="IDEMPOTENCY_KEY_CONFLICT",
                            )
                        return item, 0

                if item.current_durability >= item.max_durability:
                    raise ConflictException(
                        f"Item '{item.item_name}' is already at full durability.",
                        code="ITEM_FULL_DURABILITY",
                    )

                previous_durability = item.current_durability
                required_cost = self.durability_engine.calculate_repair_cost(item)
                res = self.durability_engine.repair_item(item, cost_paid=cost_paid)
                if not res.success or res.data is None:
                    raise ValidationException(
                        res.primary_error or "Failed to repair item.",
                        code=res.error_code or "INSUFFICIENT_GOLD",
                    )

                repaired_amount = max(0, item.max_durability - previous_durability)
                if required_cost > 0:
                    from app.services.economy_service import EconomyService

                    EconomyService().debit_gold(
                        uow=uow,
                        user_id=user_id,
                        amount=required_cost,
                        reason="item_repair",
                        reference_type="inventory_item",
                        reference_id=str(item.id),
                        idempotency_key=ledger_key,
                        manage_uow=False,
                    )

                self.repository.save(uow, item)
                if repaired_amount > 0:
                    from app.repositories.history_repository import HistoryRepository

                    HistoryRepository().record_repair(
                        uow=uow,
                        user_id=user_id,
                        inventory_item_id=item.id,
                        repaired_durability=repaired_amount,
                        cost_gold=required_cost,
                    )
                uow.flush()
                return item, repaired_amount
        except IntegrityError:
            if ledger_key is None:
                raise
            with uow:
                from app.repositories.economy_repository import EconomyRepository

                existing = EconomyRepository().get_by_idempotency_key(
                    uow, user_id, ledger_key
                )
                if existing is None or (
                    existing.reason != "item_repair"
                    or existing.reference_id != str(item_id)
                ):
                    raise ConflictException(
                        "Idempotency key was already used for a different repair operation.",
                        code="IDEMPOTENCY_KEY_CONFLICT",
                    )
                item = self._get_owned_item(uow, user_id, item_id)
                return item, 0

    def create_container(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        name: str,
        container_type: ContainerType = ContainerType.VAULT,
        visibility: ContainerVisibility = ContainerVisibility.PRIVATE,
        slot_capacity: int = 50,
        weight_capacity: float = 100.0,
    ) -> InventoryContainer:
        """Create a new player-owned inventory container."""
        with uow:
            container = InventoryContainer(
                owner_id=user_id,
                name=name,
                container_type=container_type,
                visibility=visibility,
                slot_capacity=slot_capacity,
                item_capacity=slot_capacity,
                weight_capacity=weight_capacity,
                max_weight=weight_capacity,
                current_weight=0.0,
            )
            self.container_repository.save(uow, container)
            uow.flush()
            uow.refresh(container)
            return container

    def move_item_to_container(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        target_container_id: uuid.UUID,
    ) -> Tuple[InventoryItem, Optional[uuid.UUID]]:
        """Atomically move an owned item into an owned target container with policy checks."""
        with uow:
            item = self._get_owned_item(uow, user_id, item_id)
            target = self._get_owned_container(uow, user_id, target_container_id)

            if item.is_locked:
                raise ConflictException("Locked items cannot be moved.", code="ITEM_LOCKED")
            if item.is_equipped:
                raise ConflictException("Equipped items must be unequipped before moving.", code="ITEM_EQUIPPED")

            source_container_id = item.container_id
            if source_container_id == target_container_id:
                raise ConflictException("Item is already in the target container.", code="ALREADY_IN_CONTAINER")

            cap_decision = self.capacity_policy.evaluate(target, request=1)
            if not cap_decision.granted:
                raise ConflictException(
                    cap_decision.reason or "Target container is full.",
                    code=cap_decision.code or "CONTAINER_FULL",
                )

            item_total_weight = round(item.weight * item.quantity, 2)
            wt_decision = self.weight_policy.evaluate(target, request=item_total_weight)
            if not wt_decision.granted:
                raise ConflictException(
                    wt_decision.reason or "Target container weight limit exceeded.",
                    code=wt_decision.code or "WEIGHT_CAPACITY_EXCEEDED",
                )

            if source_container_id:
                source_container = self.container_repository.get_by_id(uow, source_container_id)
                if source_container:
                    source_container.current_weight = max(
                        0.0, round(source_container.current_weight - item_total_weight, 2)
                    )
                    self.container_repository.save(uow, source_container)

            target.current_weight = round(target.current_weight + item_total_weight, 2)
            self.container_repository.save(uow, target)

            item.container_id = target.id
            self.repository.save(uow, item)
            uow.flush()
            return item, source_container_id

    def delete_container(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        container_id: uuid.UUID,
    ) -> int:
        """
        Safely soft-delete an owned container by reassigning all contained items
        to the owner's main inventory (container_id = None) so no items are lost.
        Returns the number of reassigned items.
        """
        with uow:
            container = self._get_owned_container(uow, user_id, container_id)
            items = self.repository.list_user_inventory(uow, user_id, container_id=container_id)
            reassigned = 0
            for item in items:
                item.container_id = None
                self.repository.save(uow, item)
                reassigned += 1

            container.current_weight = 0.0
            self.container_repository.save(uow, container)
            self.container_repository.delete(uow, container_id)
            uow.flush()
            return reassigned
