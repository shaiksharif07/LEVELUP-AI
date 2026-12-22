"""Crafting policy validating material requirements and level prerequisites."""

from typing import Any, Dict, List

from app.core.shared.policies.access_decision import AccessDecision
from app.core.shared.policies.base_policy import BasePolicy
from app.models.user import InventoryItem, Profile


class CraftingPolicy(BasePolicy[Profile, Dict[str, Any]]):
    """Policy evaluating whether a hunter meets crafting recipe requirements."""

    def evaluate(self, context: Profile, request: Dict[str, Any]) -> AccessDecision:
        """Evaluate level requirement and material items availability."""
        required_level = request.get("required_level", 1)
        if context.level < required_level:
            return AccessDecision.deny(
                reason=f"Requires crafting Level {required_level}. Current hunter level: {context.level}.",
                code="INSUFFICIENT_LEVEL",
            )

        required_materials: List[Dict[str, Any]] = request.get("required_materials", [])
        inventory_items: List[InventoryItem] = request.get("inventory_items", [])

        # Count quantities of materials present in inventory
        material_counts: Dict[str, int] = {}
        for item in inventory_items:
            if item.deleted_at is None:
                material_counts[item.item_name] = material_counts.get(item.item_name, 0) + item.quantity

        for mat in required_materials:
            mat_name = mat.get("name", "")
            req_qty = mat.get("quantity", 1)
            avail_qty = material_counts.get(mat_name, 0)
            if avail_qty < req_qty:
                return AccessDecision.deny(
                    reason=f"Missing material '{mat_name}'. Required: {req_qty}, Available: {avail_qty}.",
                    code="MISSING_CRAFTING_MATERIAL",
                )

        return AccessDecision.allow(reason="Crafting requirements satisfied.")
