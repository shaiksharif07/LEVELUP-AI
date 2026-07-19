import uuid
from abc import ABC, abstractmethod
from typing import Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.user import InventoryItem, ItemType, HunterRank


class InventoryRepository(ABC):
    @abstractmethod
    def get_key_by_rank(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, rank: HunterRank
    ) -> Optional[InventoryItem]:  # pragma: no cover
        pass

    @abstractmethod
    def save(
        self, uow: AbstractUnitOfWork, item: InventoryItem
    ) -> InventoryItem:  # pragma: no cover
        pass


class SQLAlchemyInventoryRepository(InventoryRepository):
    def get_key_by_rank(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, rank: HunterRank
    ) -> Optional[InventoryItem]:
        # Perform query of keys for this user and filter by metadata rank in Python
        # to ensure dialect-agnostic compatibility (SQLite/Postgres).
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.item_type == ItemType.KEY,
        )
        items = uow.db.execute(stmt).scalars().all()
        for item in items:
            if item.properties and item.properties.get("dungeon_rank") == rank.value:
                return item
        return None

    def save(self, uow: AbstractUnitOfWork, item: InventoryItem) -> InventoryItem:
        uow.db.add(item)
        return item
