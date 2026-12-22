"""Repository for querying and persisting Achievements and Hunter Progress."""

import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.achievement import (
    AchievementCategory,
    AchievementModel,
    HunterAchievementProgress,
)


class AchievementRepository(ABC):
    """Abstract interface for Achievement persistence."""

    @abstractmethod
    def get_achievement_by_id(
        self, uow: AbstractUnitOfWork, achievement_id: uuid.UUID
    ) -> Optional[AchievementModel]:
        pass

    @abstractmethod
    def get_achievement_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[AchievementModel]:
        pass

    @abstractmethod
    def get_hunter_progress(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, achievement_id: uuid.UUID
    ) -> Optional[HunterAchievementProgress]:
        pass

    @abstractmethod
    def list_user_achievements(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterAchievementProgress]:
        pass

    @abstractmethod
    def list_achievements_by_category(
        self, uow: AbstractUnitOfWork, category: AchievementCategory
    ) -> List[AchievementModel]:
        pass

    @abstractmethod
    def save_hunter_progress(
        self, uow: AbstractUnitOfWork, progress: HunterAchievementProgress
    ) -> HunterAchievementProgress:
        pass


class SQLAlchemyAchievementRepository(AchievementRepository):
    """SQLAlchemy implementation of AchievementRepository."""

    def get_achievement_by_id(
        self, uow: AbstractUnitOfWork, achievement_id: uuid.UUID
    ) -> Optional[AchievementModel]:
        return uow.db.get(AchievementModel, achievement_id)

    def get_achievement_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[AchievementModel]:
        stmt = select(AchievementModel).where(AchievementModel.name == name)
        return uow.db.execute(stmt).scalars().first()

    def get_hunter_progress(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, achievement_id: uuid.UUID
    ) -> Optional[HunterAchievementProgress]:
        stmt = select(HunterAchievementProgress).where(
            HunterAchievementProgress.user_id == user_id,
            HunterAchievementProgress.achievement_id == achievement_id,
        )
        return uow.db.execute(stmt).scalars().first()

    def list_user_achievements(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterAchievementProgress]:
        stmt = select(HunterAchievementProgress).where(HunterAchievementProgress.user_id == user_id)
        return list(uow.db.execute(stmt).scalars().all())

    def list_achievements_by_category(
        self, uow: AbstractUnitOfWork, category: AchievementCategory
    ) -> List[AchievementModel]:
        stmt = select(AchievementModel).where(AchievementModel.category == category)
        return list(uow.db.execute(stmt).scalars().all())

    def save_hunter_progress(
        self, uow: AbstractUnitOfWork, progress: HunterAchievementProgress
    ) -> HunterAchievementProgress:
        uow.db.add(progress)
        uow.db.flush()
        return progress
