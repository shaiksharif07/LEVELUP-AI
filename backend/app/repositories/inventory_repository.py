"""InventoryItem persistence repository interfaces and SQLAlchemy implementations."""

import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.item import ItemCategory
from app.models.user import HunterRank, InventoryItem, ItemType


class InventoryRepository(ABC):
    """Abstract interface for InventoryItem persistence."""

    @abstractmethod
    def get_by_id(self, uow: AbstractUnitOfWork, item_id: uuid.UUID) -> Optional[InventoryItem]:
        pass

    @abstractmethod
    def get_by_serial_number(
        self, uow: AbstractUnitOfWork, serial_number: uuid.UUID
    ) -> Optional[InventoryItem]:
        pass

    @abstractmethod
    def get_key_by_rank(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, rank: HunterRank
    ) -> Optional[InventoryItem]:
        pass

    @abstractmethod
    def list_user_inventory(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        container_id: Optional[uuid.UUID] = None,
        category: Optional[ItemCategory] = None,
        item_type: Optional[ItemType] = None,
        is_equipped: Optional[bool] = None,
        is_favorite: Optional[bool] = None,
    ) -> List[InventoryItem]:
        pass

    @abstractmethod
    def find_matching_stackable_items(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, template_id: uuid.UUID
    ) -> List[InventoryItem]:
        pass

    @abstractmethod
    def save(self, uow: AbstractUnitOfWork, item: InventoryItem) -> InventoryItem:
        pass

    @abstractmethod
    def delete(self, uow: AbstractUnitOfWork, item_id: uuid.UUID) -> bool:
        pass


class SQLAlchemyInventoryRepository(InventoryRepository):
    """SQLAlchemy implementation of InventoryRepository."""

    def get_by_id(self, uow: AbstractUnitOfWork, item_id: uuid.UUID) -> Optional[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.id == item_id,
            InventoryItem.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def get_by_serial_number(
        self, uow: AbstractUnitOfWork, serial_number: uuid.UUID
    ) -> Optional[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.serial_number == serial_number,
            InventoryItem.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def get_key_by_rank(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, rank: HunterRank
    ) -> Optional[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.item_type == ItemType.KEY,
            InventoryItem.deleted_at.is_(None),
        )
        items = uow.db.execute(stmt).scalars().all()
        for item in items:
            if item.properties and item.properties.get("dungeon_rank") == rank.value:
                return item
        return None

    def list_user_inventory(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        container_id: Optional[uuid.UUID] = None,
        category: Optional[ItemCategory] = None,
        item_type: Optional[ItemType] = None,
        is_equipped: Optional[bool] = None,
        is_favorite: Optional[bool] = None,
    ) -> List[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.deleted_at.is_(None),
        )
        if container_id:
            stmt = stmt.where(InventoryItem.container_id == container_id)
        if category:
            stmt = stmt.where(InventoryItem.category == category)
        if item_type:
            stmt = stmt.where(InventoryItem.item_type == item_type)
        if is_equipped is not None:
            stmt = stmt.where(InventoryItem.is_equipped == is_equipped)
        if is_favorite is not None:
            stmt = stmt.where(InventoryItem.is_favorite == is_favorite)

        stmt = stmt.order_by(InventoryItem.slot_index.asc(), InventoryItem.acquired_at.desc())
        return list(uow.db.execute(stmt).scalars().all())

    def find_matching_stackable_items(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, template_id: uuid.UUID
    ) -> List[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.template_id == template_id,
            InventoryItem.is_stackable.is_(True),
            InventoryItem.deleted_at.is_(None),
        ).order_by(InventoryItem.quantity.desc())
        return list(uow.db.execute(stmt).scalars().all())

    def save(self, uow: AbstractUnitOfWork, item: InventoryItem) -> InventoryItem:
        uow.db.add(item)
        return item

    def delete(self, uow: AbstractUnitOfWork, item_id: uuid.UUID) -> bool:
        item = self.get_by_id(uow, item_id)
        if item:
            item.deleted_at = datetime.now(timezone.utc)
            uow.db.add(item)
            return True
        return False
