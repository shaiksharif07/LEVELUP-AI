"""Append-only repository for player gold balances and immutable gold_ledger entries."""

import uuid
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select, update

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.economy import GoldLedgerEntry, GoldTransactionType
from app.models.user import Profile


class EconomyRepository:
    """Append-only ledger repository with atomic conditional balance updates."""

    @staticmethod
    def _is_postgresql(uow: AbstractUnitOfWork) -> bool:
        bind = uow.db.get_bind()
        return bind is not None and bind.dialect.name == "postgresql"

    def get_profile(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, for_update: bool = False
    ) -> Optional[Profile]:
        stmt = select(Profile).where(Profile.user_id == user_id)
        if for_update and self._is_postgresql(uow):
            stmt = stmt.with_for_update()
        return uow.db.execute(stmt).scalars().first()

    def get_profiles_for_update(
        self, uow: AbstractUnitOfWork, user_ids: List[uuid.UUID]
    ) -> Dict[uuid.UUID, Profile]:
        """Lock and return profiles in ascending user_id order to prevent deadlocks."""
        ordered_ids = sorted(set(user_ids))
        if not ordered_ids:
            return {}
        stmt = (
            select(Profile)
            .where(Profile.user_id.in_(ordered_ids))
            .order_by(Profile.user_id.asc())
        )
        if self._is_postgresql(uow):
            stmt = stmt.with_for_update()
        rows = uow.db.execute(stmt).scalars().all()
        return {row.user_id: row for row in rows}

    def atomic_credit(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, amount: int
    ) -> Optional[int]:
        """Atomically increment Profile.gold and return updated balance (None if missing)."""
        stmt = (
            update(Profile)
            .where(Profile.user_id == user_id)
            .values(gold=Profile.gold + amount)
        )
        result = uow.db.execute(stmt)
        if not bool(result.rowcount):  # type: ignore[attr-defined]
            return None
        new_bal = uow.db.execute(
            select(Profile.gold).where(Profile.user_id == user_id)
        ).scalar_one()
        return int(new_bal)

    def atomic_debit(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, amount: int
    ) -> Optional[int]:
        """Atomically decrement Profile.gold only if balance >= amount; returns new balance or None."""
        stmt = (
            update(Profile)
            .where(Profile.user_id == user_id, Profile.gold >= amount)
            .values(gold=Profile.gold - amount)
        )
        result = uow.db.execute(stmt)
        if not bool(result.rowcount):  # type: ignore[attr-defined]
            return None
        new_bal = uow.db.execute(
            select(Profile.gold).where(Profile.user_id == user_id)
        ).scalar_one()
        return int(new_bal)

    def get_by_idempotency_key(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, idempotency_key: str
    ) -> Optional[GoldLedgerEntry]:
        stmt = select(GoldLedgerEntry).where(
            GoldLedgerEntry.user_id == user_id,
            GoldLedgerEntry.idempotency_key == idempotency_key,
        )
        return uow.db.execute(stmt).scalars().first()

    def append_entry(
        self, uow: AbstractUnitOfWork, entry: GoldLedgerEntry
    ) -> GoldLedgerEntry:
        """Append an immutable ledger record (no update/delete operations exposed)."""
        uow.db.add(entry)
        return entry

    def list_entries(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        transaction_type: Optional[GoldTransactionType] = None,
        reason: Optional[str] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[GoldLedgerEntry], int]:
        filters = [GoldLedgerEntry.user_id == user_id]
        if transaction_type is not None:
            filters.append(GoldLedgerEntry.transaction_type == transaction_type)
        if reason:
            filters.append(GoldLedgerEntry.reason == reason)

        total = int(
            uow.db.execute(
                select(func.count(GoldLedgerEntry.id)).where(*filters)
            ).scalar()
            or 0
        )
        rows = list(
            uow.db.execute(
                select(GoldLedgerEntry)
                .where(*filters)
                .order_by(GoldLedgerEntry.created_at.desc(), GoldLedgerEntry.id.desc())
                .offset(max(0, offset))
                .limit(max(1, limit))
            )
            .scalars()
            .all()
        )
        return rows, total
