"""Pure domain engine managing Inventory item additions, removals, sorting, filtering, and state controls."""

from dataclasses import dataclass
from typing import List, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.item import ItemCategory
from app.models.user import InventoryItem, ItemType


@dataclass
class InventoryMutationPayload:
    item: InventoryItem
    modified_items: List[InventoryItem]


class InventoryEngine:
    """Pure domain engine governing inventory slots, items sorting, and grid rules."""

    def add_item_to_inventory(
        self,
        existing_items: List[InventoryItem],
        new_item: InventoryItem,
        capacity: int = 50,
    ) -> EngineResult[InventoryMutationPayload]:
        """Validate capacity and place new item in first available slot."""
        active_items = [i for i in existing_items if i.deleted_at is None]
        if len(active_items) >= capacity and not new_item.is_stackable:
            return EngineResult.fail(
                error=f"Inventory container is full. Maximum capacity is {capacity} slots.",
                code="INVENTORY_FULL",
            )

        # Assign slot_index if not set
        used_slots = {i.slot_index for i in active_items}
        next_slot = 0
        while next_slot in used_slots:
            next_slot += 1
        new_item.slot_index = next_slot

        return EngineResult.ok(
            data=InventoryMutationPayload(item=new_item, modified_items=[new_item]),
        )

    def remove_item_quantity(
        self,
        item: InventoryItem,
        quantity_to_remove: int,
    ) -> EngineResult[InventoryMutationPayload]:
        """Validate and decrement quantity from an inventory item."""
        if item.is_locked:
            return EngineResult.fail(
                error=f"Item '{item.item_name}' is locked and cannot be removed.",
                code="ITEM_LOCKED",
            )

        if quantity_to_remove <= 0:
            return EngineResult.fail(error="Quantity to remove must be greater than zero.", code="INVALID_QUANTITY")

        if item.quantity < quantity_to_remove:
            return EngineResult.fail(
                error=f"Insufficient quantity. Requested: {quantity_to_remove}, Available: {item.quantity}.",
                code="INSUFFICIENT_QUANTITY",
            )

        item.quantity -= quantity_to_remove
        return EngineResult.ok(
            data=InventoryMutationPayload(item=item, modified_items=[item]),
        )

    def sort_inventory(
        self,
        items: List[InventoryItem],
        sort_by: str = "category",
    ) -> EngineResult[List[InventoryItem]]:
        """Sort active inventory items and reindex slot positions."""
        active_items = [i for i in items if i.deleted_at is None]

        if sort_by == "rarity":
            rarity_order = {"Mythic": 0, "Legendary": 1, "Epic": 2, "Rare": 3, "Uncommon": 4, "Common": 5}
            active_items.sort(key=lambda i: (rarity_order.get(i.rarity, 99), i.item_name))
        elif sort_by == "name":
            active_items.sort(key=lambda i: i.item_name.lower())
        else:  # category / default
            active_items.sort(key=lambda i: (i.category.value if i.category else "", i.item_name))

        for index, item in enumerate(active_items):
            item.slot_index = index

        return EngineResult.ok(data=active_items)

    def filter_items(
        self,
        items: List[InventoryItem],
        category: Optional[ItemCategory] = None,
        item_type: Optional[ItemType] = None,
        search_query: Optional[str] = None,
    ) -> List[InventoryItem]:
        """Filter inventory items based on category, type, or string query."""
        results = [i for i in items if i.deleted_at is None]

        if category:
            results = [i for i in results if i.category == category]
        if item_type:
            results = [i for i in results if i.item_type == item_type]
        if search_query:
            q = search_query.lower()
            results = [i for i in results if q in i.item_name.lower()]

        return results

    def toggle_favorite(self, item: InventoryItem) -> EngineResult[bool]:
        """Toggle favorite flag on an inventory item."""
        item.is_favorite = not item.is_favorite
        return EngineResult.ok(data=item.is_favorite)

    def toggle_lock(self, item: InventoryItem) -> EngineResult[bool]:
        """Toggle lock flag on an inventory item."""
        item.is_locked = not item.is_locked
        return EngineResult.ok(data=item.is_locked)
