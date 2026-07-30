"""Service managing Hunter title unlocks, equipping, and bonus aggregation."""

import logging
import uuid
from typing import Dict, List, Optional

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.title_engine import TitleEngine
from app.models.title import HunterTitleAssociation
from app.models.user import Profile
from app.repositories.title_repository import TitleRepository

logger = logging.getLogger(__name__)


class TitleService:
    """Service orchestrating title unlocks and equipment."""

    def __init__(
        self,
        title_repository: TitleRepository,
        title_engine: Optional[TitleEngine] = None,
    ) -> None:
        self.title_repository = title_repository
        self.engine = title_engine or TitleEngine()

    def equip_title(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        title_id: uuid.UUID,
    ) -> HunterTitleAssociation:
        """Equip an active title for a hunter and update profile active title."""
        with uow:
            title_model = self.title_repository.get_title_by_id(uow, title_id)
            if not title_model:
                raise ValueError("Title not found.")

            all_user_titles = self.title_repository.list_user_titles(uow, user_id)
            target_assoc = self.title_repository.get_hunter_title(uow, user_id, title_id)

            result = self.engine.equip_title(
                target_title=title_model,
                target_association=target_assoc,
                all_user_titles=all_user_titles,
            )

            if not result.success or not result.data:
                raise ValueError(result.primary_error or "Failed to equip title.")

            saved = self.title_repository.save_hunter_title(uow, result.data)

            # Update Profile title string
            profile = uow.db.get(Profile, user_id)
            if profile:
                profile.title = title_model.name
                uow.db.add(profile)

            logger.info(f"Hunter {user_id} equipped title '{title_model.name}'.")
            return saved

    def unlock_title(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        title_id: uuid.UUID,
    ) -> HunterTitleAssociation:
        """Unlock a title for a hunter."""
        with uow:
            title_model = self.title_repository.get_title_by_id(uow, title_id)
            if not title_model:
                raise ValueError("Title not found.")

            assoc = self.title_repository.get_hunter_title(uow, user_id, title_id)
            if not assoc:
                assoc = HunterTitleAssociation(
                    user_id=user_id,
                    title_id=title_id,
                    is_unlocked=True,
                    is_active=False,
                )
            else:
                assoc.is_unlocked = True

            saved = self.title_repository.save_hunter_title(uow, assoc)
            logger.info(f"Hunter {user_id} unlocked title '{title_model.name}'.")
            return saved

    def get_active_title_bonuses(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Dict[str, int]:
        """Get aggregate passive stat bonuses from the hunter's active title."""
        with uow:
            active_assoc = self.title_repository.get_active_title(uow, user_id)
            if not active_assoc:
                return {}
            return self.engine.aggregate_title_bonuses(active_assoc.title)

    def list_user_titles(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterTitleAssociation]:
        """List all titles unlocked/owned by a user."""
        with uow:
            return self.title_repository.list_user_titles(uow, user_id)
