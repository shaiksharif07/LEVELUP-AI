"""Pure domain engine managing item stackability, merges, and splits."""

from dataclasses import dataclass
from typing import Tuple

from app.core.shared.results.engine_result import EngineResult
from app.models.user import InventoryItem


@dataclass
class StackOperationResult:
    source_item: InventoryItem
    target_item: InventoryItem
    transferred_quantity: int


class StackingEngine:
    """Pure domain engine for stacking calculations, stack merges, and stack splits."""

    def can_stack(self, item_a: InventoryItem, item_b: InventoryItem) -> bool:
        """Check if two items can be merged into a single stack."""
        if not item_a.is_stackable or not item_b.is_stackable:
            return False
        if item_a.template_id and item_b.template_id:
            if item_a.template_id != item_b.template_id:
                return False
        elif item_a.item_name != item_b.item_name:
            return False

        if item_a.is_equipped or item_b.is_equipped:
            return False

        return True

    def merge_stacks(
        self, source_item: InventoryItem, target_item: InventoryItem
    ) -> EngineResult[StackOperationResult]:
        """Merge quantity from source_item into target_item up to max_stack_size."""
        if not self.can_stack(source_item, target_item):
            return EngineResult.fail(
                error=f"Items '{source_item.item_name}' and '{target_item.item_name}' cannot be stacked together.",
                code="CANNOT_STACK",
            )

        max_capacity = target_item.max_stack_size
        available_space = max_capacity - target_item.quantity
        if available_space <= 0:
            return EngineResult.fail(
                error=f"Target stack is already full ({target_item.quantity}/{max_capacity}).",
                code="STACK_FULL",
            )

        transfer_qty = min(source_item.quantity, available_space)
        source_item.quantity -= transfer_qty
        target_item.quantity += transfer_qty

        payload = StackOperationResult(
            source_item=source_item,
            target_item=target_item,
            transferred_quantity=transfer_qty,
        )
        return EngineResult.ok(data=payload)

    def split_stack(
        self, source_item: InventoryItem, split_quantity: int
    ) -> EngineResult[Tuple[InventoryItem, int]]:
        """Validate splitting a stack into a new stack."""
        if split_quantity <= 0:
            return EngineResult.fail(error="Split quantity must be greater than zero.", code="INVALID_QUANTITY")

        if source_item.quantity <= split_quantity:
            return EngineResult.fail(
                error=f"Cannot split {split_quantity} items from stack of size {source_item.quantity}.",
                code="INSUFFICIENT_QUANTITY",
            )

        source_item.quantity -= split_quantity
        return EngineResult.ok(data=(source_item, split_quantity))
