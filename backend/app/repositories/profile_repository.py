import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.user import Profile


class ProfileRepository(ABC):
    @abstractmethod
    def get_by_id(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Optional[Profile]:  # pragma: no cover
        pass

    @abstractmethod
    def list_all(self, uow: AbstractUnitOfWork) -> List[Profile]:  # pragma: no cover
        pass

    @abstractmethod
    def save(
        self, uow: AbstractUnitOfWork, profile: Profile
    ) -> Profile:  # pragma: no cover
        pass


class SQLAlchemyProfileRepository(ProfileRepository):
    def get_by_id(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Optional[Profile]:
        return uow.db.get(Profile, user_id)

    def list_all(self, uow: AbstractUnitOfWork) -> List[Profile]:
        stmt = select(Profile)
        return list(uow.db.execute(stmt).scalars().all())

    def save(self, uow: AbstractUnitOfWork, profile: Profile) -> Profile:
        uow.db.add(profile)
        uow.db.flush()
        return profile
