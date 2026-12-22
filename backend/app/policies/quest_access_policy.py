"""Quest access policy evaluating hunter eligibility for quest templates."""

from typing import Any, Dict

from app.core.shared.policies.access_decision import AccessDecision
from app.core.shared.policies.base_policy import BasePolicy
from app.models.quest import QuestTemplate
from app.models.user import HunterRank, Profile


class QuestAccessPolicy(BasePolicy[Profile, QuestTemplate]):
    """Policy evaluating whether a hunter meets requirements to receive or accept a quest."""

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

    def evaluate(self, context: Profile, request: QuestTemplate) -> AccessDecision:
        """Evaluate quest template access against profile rank and active status."""
        if not request.is_active:
            return AccessDecision.deny(reason="Quest template is currently inactive.", code="INACTIVE_TEMPLATE")

        min_rank_attr: Any = getattr(request, "min_rank", None)
        if min_rank_attr:
            try:
                current_rank = HunterRank(context.rank)
                min_rank = HunterRank(str(min_rank_attr))
                if self.RANK_VALUES.get(current_rank, 1) < self.RANK_VALUES.get(min_rank, 1):
                    return AccessDecision.deny(
                        reason=f"Requires Rank {min_rank.value} or higher. Current rank: {current_rank.value}.",
                        code="INSUFFICIENT_RANK",
                    )
            except ValueError:
                pass

        min_level_attr: Any = getattr(request, "min_level", None)
        if min_level_attr and isinstance(min_level_attr, int):
            if context.level < min_level_attr:
                return AccessDecision.deny(
                    reason=f"Requires Level {min_level_attr} or higher. Current level: {context.level}.",
                    code="INSUFFICIENT_LEVEL",
                )

        return AccessDecision.allow(reason="Hunter satisfies quest access requirements.")
