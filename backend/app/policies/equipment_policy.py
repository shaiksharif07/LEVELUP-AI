"""Equipment access policy validating hunter eligibility to equip items."""

from typing import Dict

from app.core.shared.policies.access_decision import AccessDecision
from app.core.shared.policies.base_policy import BasePolicy
from app.models.user import HunterRank, InventoryItem, Profile


class EquipmentPolicy(BasePolicy[Profile, InventoryItem]):
    """Policy evaluating whether a hunter satisfies rank and level requirements to equip an item."""

    RANK_VALUES: Dict[HunterRank, int] = {
        HunterRank.E: 1,
        HunterRank.D: 2,
        HunterRank.C: 3,
        HunterRank.B: 4,
        HunterRank.A: 5,
        HunterRank.S: 6,
        HunterRank.NATIONAL: 7,
        HunterRank.MONARCH: 8,
    }

    def evaluate(self, context: Profile, request: InventoryItem) -> AccessDecision:
        """Evaluate if hunter profile meets rank and level requirements of an item."""
        props = request.properties or {}

        # 1. Rank requirement check
        required_rank_str = props.get("rank_requirement")
        if required_rank_str:
            try:
                curr_rank = HunterRank(context.rank)
                req_rank = HunterRank(required_rank_str)
                if self.RANK_VALUES.get(curr_rank, 1) < self.RANK_VALUES.get(req_rank, 1):
                    return AccessDecision.deny(
                        reason=f"Requires Rank {req_rank.value} or higher to equip. Current rank: {curr_rank.value}.",
                        code="INSUFFICIENT_RANK",
                    )
            except ValueError:
                pass

        # 2. Level requirement check
        required_level = props.get("level_requirement")
        if isinstance(required_level, int) and required_level > 1:
            if context.level < required_level:
                return AccessDecision.deny(
                    reason=f"Requires Level {required_level} or higher to equip. Current level: {context.level}.",
                    code="INSUFFICIENT_LEVEL",
                )

        return AccessDecision.allow(reason="Hunter is eligible to equip this item.")
