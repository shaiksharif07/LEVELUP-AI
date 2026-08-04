"""Inventory capacity policy validating container item slot limits."""

from app.core.shared.policies.access_decision import AccessDecision
from app.core.shared.policies.base_policy import BasePolicy
from app.models.inventory import InventoryContainer


class InventoryCapacityPolicy(BasePolicy[InventoryContainer, int]):
    """Policy validating if container has sufficient capacity to receive additional item slots."""

    def evaluate(self, context: InventoryContainer, request: int) -> AccessDecision:
        """Evaluate container slot capacity against additional requested slots."""
        items_count = len([i for i in context.items if i.deleted_at is None]) if context.items else 0
        requested_slots = request if request > 0 else 1

        if items_count + requested_slots > context.slot_capacity:
            return AccessDecision.deny(
                reason=f"Container '{context.name}' is full. Occupied: {items_count}/{context.slot_capacity} slots.",
                code="CONTAINER_FULL",
            )

        return AccessDecision.allow(reason="Container has sufficient available capacity.")
