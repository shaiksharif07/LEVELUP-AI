"""Service handling achievement progress tracking and reward distribution."""

import logging
import uuid
from typing import List, Optional

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.achievement_engine import AchievementEngine
from app.models.achievement import HunterAchievementProgress
from app.repositories.achievement_repository import AchievementRepository
from app.services.economy_service import EconomyService

logger = logging.getLogger(__name__)


class AchievementService:
    """Service orchestrating achievement evaluation and reward application."""

    def __init__(
        self,
        achievement_repository: AchievementRepository,
        achievement_engine: Optional[AchievementEngine] = None,
        economy_service: Optional[EconomyService] = None,
    ) -> None:
        self.achievement_repository = achievement_repository
        self.engine = achievement_engine or AchievementEngine()
        self.economy_service = economy_service or EconomyService()

    def track_achievement_progress(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        achievement_id: uuid.UUID,
        increment_by: int = 1,
    ) -> HunterAchievementProgress:
        """Increment progress for a specified achievement and apply rewards if unlocked."""
        with uow:
            achievement = self.achievement_repository.get_achievement_by_id(uow, achievement_id)
            if not achievement:
                raise ValueError("Achievement model not found.")

            current_record = self.achievement_repository.get_hunter_progress(uow, user_id, achievement_id)

            result = self.engine.evaluate_progress(
                achievement=achievement,
                current_progress_record=current_record,
                user_id=user_id,
                increment_amount=increment_by,
            )


            if not result.success or not result.data:
                raise ValueError(result.primary_error or "Failed to track achievement progress.")

            saved_record = self.achievement_repository.save_hunter_progress(uow, result.data)

            # Apply gold reward atomically via centralized EconomyService if newly completed
            if result.events and achievement.gold_reward > 0:
                self.economy_service.credit_gold(
                    uow=uow,
                    user_id=user_id,
                    amount=achievement.gold_reward,
                    reason="achievement_unlocked",
                    reference_type="achievement",
                    reference_id=str(achievement.id),
                    idempotency_key=f"achievement:{user_id}:{achievement.id}",
                    manage_uow=False,
                )

            uow.collect_events(result.events)
            logger.info(f"Hunter {user_id} achievement progress updated for '{achievement.name}'.")
            return saved_record

    def list_user_achievements(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterAchievementProgress]:
        """List all achievement progress records for a user."""
        with uow:
            return self.achievement_repository.list_user_achievements(uow, user_id)
