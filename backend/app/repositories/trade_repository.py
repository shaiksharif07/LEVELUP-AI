"""Repository for player-to-player Trade persistence with deterministic PG row locking."""

import uuid
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, or_, select, update

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.inventory import InventoryContainer, TradeHistory
from app.models.trade import Trade, TradeStatus
from app.models.user import InventoryItem, Profile, User


class TradeRepository:
    """SQLAlchemy repository for ``trades`` and atomic exchange row locks."""

    @staticmethod
    def _is_postgresql(uow: AbstractUnitOfWork) -> bool:
        bind = uow.db.get_bind()
        return bind is not None and bind.dialect.name == "postgresql"

    def save(self, uow: AbstractUnitOfWork, trade: Trade) -> Trade:
        uow.db.add(trade)
        return trade

    def get_by_id(
        self, uow: AbstractUnitOfWork, trade_id: uuid.UUID, for_update: bool = False
    ) -> Optional[Trade]:
        stmt = select(Trade).where(Trade.id == trade_id)
        if for_update and self._is_postgresql(uow):
            stmt = stmt.with_for_update()
        return uow.db.execute(stmt).scalars().first()

    def get_by_idempotency_key(
        self, uow: AbstractUnitOfWork, initiator_id: uuid.UUID, idempotency_key: str
    ) -> Optional[Trade]:
        stmt = select(Trade).where(
            Trade.initiator_id == initiator_id,
            Trade.idempotency_key == idempotency_key,
        )
        return uow.db.execute(stmt).scalars().first()

    def get_user(self, uow: AbstractUnitOfWork, user_id: uuid.UUID) -> Optional[User]:
        stmt = select(User).where(User.id == user_id)
        return uow.db.execute(stmt).scalars().first()

    def get_profiles_for_update(
        self, uow: AbstractUnitOfWork, user_ids: List[uuid.UUID]
    ) -> Dict[uuid.UUID, Profile]:
        """Lock and fetch profiles ordered by user_id ASC to prevent deadlocks."""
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

    def get_items_for_update(
        self, uow: AbstractUnitOfWork, item_ids: List[uuid.UUID]
    ) -> Dict[uuid.UUID, InventoryItem]:
        """Lock and fetch active inventory items ordered by id ASC to prevent deadlocks."""
        ordered_ids = sorted(set(item_ids))
        if not ordered_ids:
            return {}
        stmt = (
            select(InventoryItem)
            .where(
                InventoryItem.id.in_(ordered_ids),
                InventoryItem.deleted_at.is_(None),
            )
            .order_by(InventoryItem.id.asc())
        )
        if self._is_postgresql(uow):
            stmt = stmt.with_for_update()
        rows = uow.db.execute(stmt).scalars().all()
        return {row.id: row for row in rows}

    def get_containers_for_update(
        self, uow: AbstractUnitOfWork, container_ids: List[uuid.UUID]
    ) -> Dict[uuid.UUID, InventoryContainer]:
        ordered_ids = sorted(set(container_ids))
        if not ordered_ids:
            return {}
        stmt = (
            select(InventoryContainer)
            .where(InventoryContainer.id.in_(ordered_ids))
            .order_by(InventoryContainer.id.asc())
        )
        if self._is_postgresql(uow):
            stmt = stmt.with_for_update()
        rows = uow.db.execute(stmt).scalars().all()
        return {row.id: row for row in rows}

    def claim_pending_transition(
        self,
        uow: AbstractUnitOfWork,
        trade_id: uuid.UUID,
        new_status: TradeStatus,
        resolved_at,
    ) -> bool:
        """Atomic compare-and-swap PENDING -> new_status (protects SQLite & PostgreSQL)."""
        stmt = (
            update(Trade)
            .where(Trade.id == trade_id, Trade.status == TradeStatus.PENDING)
            .values(
                status=new_status,
                resolved_at=resolved_at,
                updated_at=resolved_at,
            )
        )
        result = uow.db.execute(stmt)
        uow.db.flush()
        return bool(result.rowcount)  # type: ignore[attr-defined]

    def record_trade_history(
        self,
        uow: AbstractUnitOfWork,
        sender_id: uuid.UUID,
        receiver_id: uuid.UUID,
        inventory_item_id: uuid.UUID,
    ) -> TradeHistory:
        record = TradeHistory(
            sender_id=sender_id,
            receiver_id=receiver_id,
            inventory_item_id=inventory_item_id,
        )
        uow.db.add(record)
        return record

    def list_trades(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        status: Optional[TradeStatus] = None,
        role: str = "all",
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[Trade], int]:
        if role == "initiated":
            participant_filter = Trade.initiator_id == user_id
        elif role == "received":
            participant_filter = Trade.counterparty_id == user_id
        else:
            participant_filter = or_(
                Trade.initiator_id == user_id,
                Trade.counterparty_id == user_id,
            )

        filters = [participant_filter]
        if status is not None:
            filters.append(Trade.status == status)

        total = int(
            uow.db.execute(select(func.count(Trade.id)).where(*filters)).scalar() or 0
        )
        rows = list(
            uow.db.execute(
                select(Trade)
                .where(*filters)
                .order_by(Trade.created_at.desc(), Trade.id.desc())
                .offset(max(0, offset))
                .limit(max(1, limit))
            )
            .scalars()
            .all()
        )
        return rows, total
