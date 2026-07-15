import uuid
from abc import ABC, abstractmethod
from datetime import date
from typing import Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.user import DailyProgress


class DailyProgressRepository(ABC):
    @abstractmethod
    def get_by_user_and_date(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, target_date: date
    ) -> Optional[DailyProgress]:  # pragma: no cover
        pass

    @abstractmethod
    def save(
        self, uow: AbstractUnitOfWork, progress: DailyProgress
    ) -> DailyProgress:  # pragma: no cover
        pass


class SQLAlchemyDailyProgressRepository(DailyProgressRepository):
    def get_by_user_and_date(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, target_date: date
    ) -> Optional[DailyProgress]:
        stmt = select(DailyProgress).where(
            DailyProgress.user_id == user_id, DailyProgress.date == target_date
        )
        return uow.db.execute(stmt).scalars().first()

    def save(self, uow: AbstractUnitOfWork, progress: DailyProgress) -> DailyProgress:
        uow.db.add(progress)
        uow.db.flush()
        return progress
