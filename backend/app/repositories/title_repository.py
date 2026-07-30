"""Repository for querying and persisting Titles and HunterTitle associations."""

import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.title import HunterTitleAssociation, TitleModel


class TitleRepository(ABC):
    """Abstract interface for Title persistence."""

    @abstractmethod
    def get_title_by_id(
        self, uow: AbstractUnitOfWork, title_id: uuid.UUID
    ) -> Optional[TitleModel]:
        pass

    @abstractmethod
    def get_title_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[TitleModel]:
        pass

    @abstractmethod
    def get_hunter_title(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, title_id: uuid.UUID
    ) -> Optional[HunterTitleAssociation]:
        pass

    @abstractmethod
    def get_active_title(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Optional[HunterTitleAssociation]:
        pass

    @abstractmethod
    def list_user_titles(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterTitleAssociation]:
        pass

    @abstractmethod
    def save_hunter_title(
        self, uow: AbstractUnitOfWork, hunter_title: HunterTitleAssociation
    ) -> HunterTitleAssociation:
        pass


class SQLAlchemyTitleRepository(TitleRepository):
    """SQLAlchemy implementation of TitleRepository."""

    def get_title_by_id(
        self, uow: AbstractUnitOfWork, title_id: uuid.UUID
    ) -> Optional[TitleModel]:
        return uow.db.get(TitleModel, title_id)

    def get_title_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[TitleModel]:
        stmt = select(TitleModel).where(TitleModel.name == name)
        return uow.db.execute(stmt).scalars().first()

    def get_hunter_title(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, title_id: uuid.UUID
    ) -> Optional[HunterTitleAssociation]:
        stmt = select(HunterTitleAssociation).where(
            HunterTitleAssociation.user_id == user_id,
            HunterTitleAssociation.title_id == title_id,
        )
        return uow.db.execute(stmt).scalars().first()

    def get_active_title(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Optional[HunterTitleAssociation]:
        stmt = select(HunterTitleAssociation).where(
            HunterTitleAssociation.user_id == user_id,
            HunterTitleAssociation.is_active.is_(True),
        )
        return uow.db.execute(stmt).scalars().first()

    def list_user_titles(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterTitleAssociation]:
        stmt = select(HunterTitleAssociation).where(HunterTitleAssociation.user_id == user_id)
        return list(uow.db.execute(stmt).scalars().all())

    def save_hunter_title(
        self, uow: AbstractUnitOfWork, hunter_title: HunterTitleAssociation
    ) -> HunterTitleAssociation:
        uow.db.add(hunter_title)
        uow.db.flush()
        return hunter_title
