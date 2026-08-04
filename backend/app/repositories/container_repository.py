"""InventoryContainer repository interfaces and SQLAlchemy implementations."""

import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.inventory import InventoryContainer
from app.models.item import ContainerType


class ContainerRepository(ABC):
    """Abstract interface for InventoryContainer persistence."""

    @abstractmethod
    def get_by_id(self, uow: AbstractUnitOfWork, container_id: uuid.UUID) -> Optional[InventoryContainer]:
        pass

    @abstractmethod
    def get_player_main_container(
        self, uow: AbstractUnitOfWork, owner_id: uuid.UUID
    ) -> Optional[InventoryContainer]:
        pass

    @abstractmethod
    def list_containers_by_owner(
        self, uow: AbstractUnitOfWork, owner_id: uuid.UUID, container_type: Optional[ContainerType] = None
    ) -> List[InventoryContainer]:
        pass

    @abstractmethod
    def save(self, uow: AbstractUnitOfWork, container: InventoryContainer) -> InventoryContainer:
        pass

    @abstractmethod
    def delete(self, uow: AbstractUnitOfWork, container_id: uuid.UUID) -> bool:
        pass


class SQLAlchemyContainerRepository(ContainerRepository):
    """SQLAlchemy implementation of ContainerRepository."""

    def get_by_id(self, uow: AbstractUnitOfWork, container_id: uuid.UUID) -> Optional[InventoryContainer]:
        stmt = select(InventoryContainer).where(
            InventoryContainer.id == container_id,
            InventoryContainer.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def get_player_main_container(
        self, uow: AbstractUnitOfWork, owner_id: uuid.UUID
    ) -> Optional[InventoryContainer]:
        stmt = select(InventoryContainer).where(
            InventoryContainer.owner_id == owner_id,
            InventoryContainer.container_type == ContainerType.PLAYER_INVENTORY,
            InventoryContainer.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def list_containers_by_owner(
        self, uow: AbstractUnitOfWork, owner_id: uuid.UUID, container_type: Optional[ContainerType] = None
    ) -> List[InventoryContainer]:
        stmt = select(InventoryContainer).where(
            InventoryContainer.owner_id == owner_id,
            InventoryContainer.deleted_at.is_(None),
        )
        if container_type:
            stmt = stmt.where(InventoryContainer.container_type == container_type)

        return list(uow.db.execute(stmt).scalars().all())

    def save(self, uow: AbstractUnitOfWork, container: InventoryContainer) -> InventoryContainer:
        uow.db.add(container)
        return container

    def delete(self, uow: AbstractUnitOfWork, container_id: uuid.UUID) -> bool:
        container = self.get_by_id(uow, container_id)
        if container:
            container.deleted_at = datetime.now(timezone.utc)
            uow.db.add(container)
            return True
        return False
