"""Pure domain engine managing item durability degradation, repair costs, and stat penalties."""

from dataclasses import dataclass

from app.core.shared.results.engine_result import EngineResult
from app.models.user import InventoryItem


@dataclass
class DurabilityOperationResult:
    item: InventoryItem
    current_durability: int
    max_durability: int
    is_broken: bool
    stat_multiplier: float


class DurabilityEngine:
    """Pure domain engine governing item wear, repairs, and broken penalties."""

    def degrade_durability(
        self, item: InventoryItem, amount: int = 1
    ) -> EngineResult[DurabilityOperationResult]:
        """Degrade item durability upon hit or skill usage."""
        if amount <= 0:
            amount = 1

        item.current_durability = max(0, item.current_durability - amount)
        is_broken = item.current_durability == 0
        multiplier = 0.0 if is_broken else (0.5 if item.current_durability < (item.max_durability * 0.2) else 1.0)

        res = DurabilityOperationResult(
            item=item,
            current_durability=item.current_durability,
            max_durability=item.max_durability,
            is_broken=is_broken,
            stat_multiplier=multiplier,
        )

        return EngineResult.ok(data=res)

    def calculate_repair_cost(
        self, item: InventoryItem, cost_per_durability_point: int = 5
    ) -> int:
        """Calculate gold cost required to fully repair item durability."""
        missing = max(0, item.max_durability - item.current_durability)
        return missing * cost_per_durability_point

    def repair_item(
        self, item: InventoryItem, cost_paid: int, cost_per_durability_point: int = 5
    ) -> EngineResult[DurabilityOperationResult]:
        """Repair item durability."""
        required_cost = self.calculate_repair_cost(item, cost_per_durability_point)
        if cost_paid < required_cost:
            return EngineResult.fail(
                error=f"Insufficient gold for repair. Required: {required_cost}, Paid: {cost_paid}.",
                code="INSUFFICIENT_GOLD",
            )

        item.current_durability = item.max_durability
        res = DurabilityOperationResult(
            item=item,
            current_durability=item.current_durability,
            max_durability=item.max_durability,
            is_broken=False,
            stat_multiplier=1.0,
        )
        return EngineResult.ok(data=res)
