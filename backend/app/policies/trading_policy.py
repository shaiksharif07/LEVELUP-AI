"""Trading policy validating item tradeability and binding status."""

from typing import Any

from app.core.shared.policies.access_decision import AccessDecision
from app.core.shared.policies.base_policy import BasePolicy
from app.models.item import BoundStatus, ItemCategory
from app.models.user import InventoryItem


class TradingPolicy(BasePolicy[InventoryItem, Any]):
    """Policy evaluating trade eligibility for an item."""

    def evaluate(self, context: InventoryItem, request: Any = None) -> AccessDecision:
        """Evaluate if item can be traded to another hunter."""
        if not context.tradeable:
            return AccessDecision.deny(
                reason=f"Item '{context.item_name}' is not tradeable.",
                code="ITEM_UNTRADEABLE",
            )

        if context.is_locked:
            return AccessDecision.deny(
                reason=f"Item '{context.item_name}' is locked.",
                code="ITEM_LOCKED",
            )

        if context.is_equipped:
            return AccessDecision.deny(
                reason=f"Equipped item '{context.item_name}' cannot be traded.",
                code="ITEM_EQUIPPED",
            )

        if context.bound_status in [BoundStatus.SOULBOUND, BoundStatus.QUEST_BOUND, BoundStatus.ACCOUNT_BOUND]:
            return AccessDecision.deny(
                reason=f"Bound status '{context.bound_status.value}' prevents trading item '{context.item_name}'.",
                code="ITEM_BOUND",
            )

        if context.category == ItemCategory.QUEST_ITEM:
            return AccessDecision.deny(
                reason=f"Quest item '{context.item_name}' cannot be traded.",
                code="QUEST_ITEM_UNTRADEABLE",
            )

        return AccessDecision.allow(reason="Item is eligible for trading.")
