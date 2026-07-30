"""Repository for querying Loot tables and drop rules."""

import uuid
from abc import ABC, abstractmethod
from typing import Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.equipment import LootTable
from app.models.user import HunterRank


class LootRepository(ABC):
    """Abstract interface for Loot Table querying and persistence."""

    @abstractmethod
    def get_loot_table_by_id(
        self, uow: AbstractUnitOfWork, table_id: uuid.UUID
    ) -> Optional[LootTable]:
        pass

    @abstractmethod
    def get_loot_table_by_rank(
        self, uow: AbstractUnitOfWork, rank: HunterRank
    ) -> Optional[LootTable]:
        pass

    @abstractmethod
    def save_loot_table(
        self, uow: AbstractUnitOfWork, loot_table: LootTable
    ) -> LootTable:
        pass


class SQLAlchemyLootRepository(LootRepository):
    """SQLAlchemy implementation of LootRepository."""

    def get_loot_table_by_id(
        self, uow: AbstractUnitOfWork, table_id: uuid.UUID
    ) -> Optional[LootTable]:
        return uow.db.get(LootTable, table_id)

    def get_loot_table_by_rank(
        self, uow: AbstractUnitOfWork, rank: HunterRank
    ) -> Optional[LootTable]:
        stmt = select(LootTable).where(LootTable.rank_requirement == rank)
        return uow.db.execute(stmt).scalars().first()

    def save_loot_table(
        self, uow: AbstractUnitOfWork, loot_table: LootTable
    ) -> LootTable:
        uow.db.add(loot_table)
        uow.db.flush()
        return loot_table
