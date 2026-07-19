from typing import Dict, Optional
from pydantic import BaseModel

from app.models.dungeon import DungeonTemplate
from app.models.user import HunterRank, Profile


class AccessDecision(BaseModel):
    allowed: bool
    reason: Optional[str] = None
    required_rank: Optional[HunterRank] = None
    current_rank: Optional[HunterRank] = None


class DungeonAccessPolicy:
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

    def can_access(self, profile: Profile, template: DungeonTemplate) -> AccessDecision:
        """
        Determines if a Hunter's rank meets the eligibility criteria of a Dungeon Template.
        """
        # Resolve Profile string rank to HunterRank enum
        try:
            current_hunter_rank = HunterRank(profile.rank)
        except ValueError:
            current_hunter_rank = HunterRank.E

        req_rank = template.rank_requirement

        curr_value = self.RANK_VALUES.get(current_hunter_rank, 1)
        req_value = self.RANK_VALUES.get(req_rank, 1)

        if curr_value < req_value:
            return AccessDecision(
                allowed=False,
                reason=f"Access Denied: Requires Rank {req_rank.value} or higher. Current rank: {current_hunter_rank.value}.",
                required_rank=req_rank,
                current_rank=current_hunter_rank,
            )

        return AccessDecision(
            allowed=True,
            reason="Access Granted: Hunter rank eligibility verified.",
            required_rank=req_rank,
            current_rank=current_hunter_rank,
        )
