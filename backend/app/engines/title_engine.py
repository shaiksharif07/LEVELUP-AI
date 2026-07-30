"""Pure domain engine managing Title unlock conditions and stat bonus aggregation."""

from dataclasses import dataclass
from typing import Dict, List, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.title import HunterTitleAssociation, TitleModel


@dataclass
class TitleUnlockedEvent:
    """Domain event emitted when a new title is unlocked by a hunter."""

    user_id: str
    title_name: str
    event_type: str = "TitleUnlockedEvent"


class TitleEngine:
    """Pure domain engine managing title equip logic and stat bonus aggregation."""

    def equip_title(
        self,
        target_title: TitleModel,
        target_association: Optional[HunterTitleAssociation],
        all_user_titles: List[HunterTitleAssociation],
    ) -> EngineResult[HunterTitleAssociation]:
        """Equip an active title, deactivating any previously active title."""
        if not target_association or not target_association.is_unlocked:
            return EngineResult.fail(
                error=f"Title '{target_title.name}' is not unlocked.",
                code="TITLE_NOT_UNLOCKED",
            )

        # Deactivate all other titles
        for assoc in all_user_titles:
            assoc.is_active = False

        target_association.is_active = True
        return EngineResult.ok(data=target_association)

    def aggregate_title_bonuses(
        self, active_title: Optional[TitleModel]
    ) -> Dict[str, int]:
        """Calculate stat bonuses provided by the active title."""
        totals: Dict[str, int] = {}
        if not active_title:
            return totals

        bonuses = active_title.passive_stat_bonuses or {}
        for stat, val in bonuses.items():
            if isinstance(val, (int, float)):
                totals[stat.lower()] = totals.get(stat.lower(), 0) + int(val)

        return totals
