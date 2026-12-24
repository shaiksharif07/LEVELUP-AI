"""Service orchestrating the complete Hunter progression pipeline."""

import logging
import uuid
from typing import Dict, Optional

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.progression_engine import (
    HunterProgressionUpdatePayload,
    ProgressionEngine,
)
from app.engines.stat_calculation_engine import StatCalculationEngine
from app.models.hunter import AttributeType
from app.models.user import Profile
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.hunter_attribute_repository import (
    SQLAlchemyHunterAttributeRepository,
)
from app.repositories.title_repository import SQLAlchemyTitleRepository
from app.services.economy_service import EconomyService
from app.services.equipment_service import EquipmentQueryService
from app.services.level_service import LevelService

logger = logging.getLogger(__name__)


class ProgressionService:
    """Central orchestrator coordinating Hunter progression across bounded contexts."""

    def __init__(
        self,
        level_service: Optional[LevelService] = None,
        stat_engine: Optional[StatCalculationEngine] = None,
        progression_engine: Optional[ProgressionEngine] = None,
    ) -> None:
        self.level_service = level_service or LevelService()
        self.stat_engine = stat_engine or StatCalculationEngine()
        self.progression_engine = progression_engine or ProgressionEngine()

        self.attribute_repo = SQLAlchemyHunterAttributeRepository()
        self.equipment_repo = SQLAlchemyEquipmentRepository()
        self.title_repo = SQLAlchemyTitleRepository()
        self.equipment_query = EquipmentQueryService(equipment_repository=self.equipment_repo)
        self.economy_service = EconomyService()

    def process_progression_reward(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        xp_gained: int,
        gold_gained: int = 0,
        source: str = "quest_completion",
    ) -> HunterProgressionUpdatePayload:
        """Execute end-to-end progression loop: grant XP -> Level Up -> update stats/power score -> persist."""
        if xp_gained < 0:
            raise ValueError("xp_gained cannot be negative.")
        if gold_gained < 0:
            raise ValueError("gold_gained cannot be negative.")
        with uow:
            # 1. Process XP & Level Progression
            level_payload = self.level_service.grant_xp(
                uow=uow,
                user_id=user_id,
                xp_amount=xp_gained,
                source=source,
            )

            profile = uow.db.get(Profile, user_id)
            if not profile:
                raise ValueError("Hunter profile not found.")

            if gold_gained > 0:
                self.economy_service.credit_gold(
                    uow=uow,
                    user_id=user_id,
                    amount=gold_gained,
                    reason=source,
                    reference_type="progression",
                    reference_id=source,
                    manage_uow=False,
                )
                uow.db.refresh(profile)

            # 2. Gather Attributes (exclude cached equipment_bonus to prevent double counting)
            attr_records = self.attribute_repo.list_attributes_for_user(uow, user_id)
            attr_map: Dict[AttributeType, int] = {
                rec.attribute_type: int(rec.base_value) + int(rec.bonus_value or 0)
                for rec in attr_records
            }
            buff_bonuses: Dict[str, int] = {}
            for rec in attr_records:
                if rec.buff_bonus:
                    key = rec.attribute_type.value.lower()
                    buff_bonuses[key] = buff_bonuses.get(key, 0) + int(rec.buff_bonus)

            # 3. Gather authoritative equipment stat bonuses (enchant + durability + deduped affixes)
            eq_bonuses, _ = self.equipment_query.resolve_effective_combat_bonuses(uow, user_id)

            # 4. Gather Title Stat Bonuses
            active_title_assoc = self.title_repo.get_active_title(uow, user_id)
            title_bonuses: Dict[str, int] = {}
            if active_title_assoc and active_title_assoc.title:
                raw_b = active_title_assoc.title.passive_stat_bonuses or {}
                title_bonuses = {k.lower(): int(v) for k, v in raw_b.items() if isinstance(v, (int, float))}

            # 5. Calculate Derived Stats & Power Score via StatCalculationEngine
            stat_result = self.stat_engine.calculate_stats(
                attributes=attr_map,
                equipment_bonuses=eq_bonuses,
                title_bonuses=title_bonuses,
                buff_bonuses=buff_bonuses,
            )

            if not stat_result.success or not stat_result.data:
                raise ValueError(stat_result.primary_error or "Failed to calculate derived stats.")

            calc_stats = stat_result.data

            # 6. Update Profile Power Score
            profile.power_score = calc_stats.power_score
            uow.db.add(profile)

            # 7. Orchestrate final progression payload via ProgressionEngine
            result = self.progression_engine.evaluate_progression_step(
                user_id=user_id,
                level_payload=level_payload,
                calculated_stats=calc_stats,
                xp_gained=xp_gained,
                gold_gained=gold_gained,
            )

            if not result.success or not result.data:
                raise ValueError(result.primary_error or "Failed to evaluate progression step.")

            logger.info(
                f"Progression processed for Hunter {user_id}: +{xp_gained} XP, +{gold_gained} Gold. New Power Score: {calc_stats.power_score}."
            )
            return result.data
