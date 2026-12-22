"""Dungeon Gate access policy inheriting from BasePolicy."""

from typing import Dict, Optional

from pydantic import BaseModel

from app.core.shared.policies.access_decision import (
    AccessDecision as SharedAccessDecision,
)
from app.core.shared.policies.base_policy import BasePolicy
from app.models.dungeon import DungeonTemplate
from app.models.user import HunterRank, Profile


class AccessDecision(BaseModel):
    """Backwards-compatible AccessDecision schema for legacy callers."""

    allowed: bool
    reason: Optional[str] = None
    required_rank: Optional[HunterRank] = None
    current_rank: Optional[HunterRank] = None


class DungeonAccessPolicy(BasePolicy[Profile, DungeonTemplate]):
    """Access policy evaluating Hunter eligibility for Dungeon templates."""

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

    def evaluate(self, context: Profile, request: DungeonTemplate) -> SharedAccessDecision:
        """Evaluate access using the standard BasePolicy contract."""
        try:
            current_hunter_rank = HunterRank(context.rank)
        except ValueError:
            current_hunter_rank = HunterRank.E

        req_rank = request.rank_requirement
        curr_value = self.RANK_VALUES.get(current_hunter_rank, 1)
        req_value = self.RANK_VALUES.get(req_rank, 1)

        if curr_value < req_value:
            return SharedAccessDecision.deny(
                reason=f"Access Denied: Requires Rank {req_rank.value} or higher. Current rank: {current_hunter_rank.value}.",
                code="INSUFFICIENT_RANK",
                metadata={"required_rank": req_rank.value, "current_rank": current_hunter_rank.value},
            )

        return SharedAccessDecision.allow(
            reason="Access Granted: Hunter rank eligibility verified.",
            metadata={"required_rank": req_rank.value, "current_rank": current_hunter_rank.value},
        )

    def can_access(self, profile: Profile, template: DungeonTemplate) -> AccessDecision:
        """Backwards-compatible helper returning legacy AccessDecision schema."""
        decision = self.evaluate(context=profile, request=template)
        try:
            current_hunter_rank = HunterRank(profile.rank)
        except ValueError:
            current_hunter_rank = HunterRank.E

        return AccessDecision(
            allowed=decision.granted,
            reason=decision.reason,
            required_rank=template.rank_requirement,
            current_rank=current_hunter_rank,
        )
