"""Weight limit policy validating container weight capacity limits."""

from app.core.shared.policies.access_decision import AccessDecision
from app.core.shared.policies.base_policy import BasePolicy
from app.models.inventory import InventoryContainer


class WeightLimitPolicy(BasePolicy[InventoryContainer, float]):
    """Policy validating if container weight capacity permits adding weight."""

    def evaluate(self, context: InventoryContainer, request: float) -> AccessDecision:
        """Evaluate weight limit against additional requested weight."""
        additional_weight = request if request > 0 else 0.0
        projected_weight = context.current_weight + additional_weight

        if projected_weight > context.max_weight:
            return AccessDecision.deny(
                reason=f"Weight capacity exceeded. Current: {context.current_weight:.1f}kg, Additional: {additional_weight:.1f}kg, Max: {context.max_weight:.1f}kg.",
                code="WEIGHT_CAPACITY_EXCEEDED",
            )

        return AccessDecision.allow(reason="Weight limit check passed.")
