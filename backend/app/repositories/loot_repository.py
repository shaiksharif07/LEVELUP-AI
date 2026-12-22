"""Repository for querying Loot tables, drop rules, idempotency records, and loot history."""

import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import func, select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.equipment import LootTable
from app.models.user import AuditLog, HunterRank, InventoryItem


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

    @abstractmethod
    def has_claim_key(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, claim_marker: str
    ) -> bool:
        pass

    @abstractmethod
    def record_audit_event(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, event_type: str, details: str
    ) -> AuditLog:
        pass

    @abstractmethod
    def list_loot_history(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, limit: int = 20, offset: int = 0
    ) -> List[InventoryItem]:
        pass

    @abstractmethod
    def count_loot_history(self, uow: AbstractUnitOfWork, user_id: uuid.UUID) -> int:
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

    def has_claim_key(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, claim_marker: str
    ) -> bool:
        stmt = select(AuditLog.id).where(
            AuditLog.user_id == user_id,
            AuditLog.event_type == "LOOT_CLAIMED",
            AuditLog.details == claim_marker,
        )
        return uow.db.execute(stmt).first() is not None

    def record_audit_event(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, event_type: str, details: str
    ) -> AuditLog:
        entry = AuditLog(
            user_id=user_id,
            event_type=event_type,
            details=details[:255],
        )
        uow.db.add(entry)
        return entry

    def _loot_history_filter(self, stmt, user_id: uuid.UUID):
        return stmt.where(
            InventoryItem.user_id == user_id,
            InventoryItem.acquired_source.ilike("loot%"),
            InventoryItem.deleted_at.is_(None),
        )

    def list_loot_history(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, limit: int = 20, offset: int = 0
    ) -> List[InventoryItem]:
        stmt = self._loot_history_filter(select(InventoryItem), user_id)
        stmt = stmt.order_by(InventoryItem.acquired_at.desc()).limit(limit).offset(offset)
        return list(uow.db.execute(stmt).scalars().all())

    def count_loot_history(self, uow: AbstractUnitOfWork, user_id: uuid.UUID) -> int:
        stmt = self._loot_history_filter(select(func.count(InventoryItem.id)), user_id)
        return int(uow.db.execute(stmt).scalar() or 0)
