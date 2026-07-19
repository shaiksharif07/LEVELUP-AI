import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.dungeon import DungeonInstance, DungeonInstanceStatus, DungeonTemplate


class DungeonRepository(ABC):
    @abstractmethod
    def get_template_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[DungeonTemplate]:  # pragma: no cover
        pass

    @abstractmethod
    def get_instance_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[DungeonInstance]:  # pragma: no cover
        pass

    @abstractmethod
    def list_active_instances(
        self, uow: AbstractUnitOfWork
    ) -> List[DungeonInstance]:  # pragma: no cover
        pass

    @abstractmethod
    def save_template(
        self, uow: AbstractUnitOfWork, template: DungeonTemplate
    ) -> DungeonTemplate:  # pragma: no cover
        pass

    @abstractmethod
    def save_instance(
        self, uow: AbstractUnitOfWork, instance: DungeonInstance
    ) -> DungeonInstance:  # pragma: no cover
        pass


class SQLAlchemyDungeonRepository(DungeonRepository):
    def get_template_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[DungeonTemplate]:
        return uow.db.get(DungeonTemplate, id)

    def get_instance_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[DungeonInstance]:
        return uow.db.get(DungeonInstance, id)

    def list_active_instances(self, uow: AbstractUnitOfWork) -> List[DungeonInstance]:
        stmt = select(DungeonInstance).where(
            DungeonInstance.status == DungeonInstanceStatus.OPEN
        )
        return list(uow.db.execute(stmt).scalars().all())

    def save_template(
        self, uow: AbstractUnitOfWork, template: DungeonTemplate
    ) -> DungeonTemplate:
        uow.db.add(template)
        return template

    def save_instance(
        self, uow: AbstractUnitOfWork, instance: DungeonInstance
    ) -> DungeonInstance:
        uow.db.add(instance)
        return instance
