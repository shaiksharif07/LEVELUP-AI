"""Repository for inventory repair and trade audit history queries."""

import uuid
from typing import List, Optional, Tuple

from sqlalchemy import func, or_, select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.inventory import RepairHistory, TradeHistory


class HistoryRepository:
    """SQLAlchemy repository backed by existing ``repair_history`` and ``trade_history`` tables."""

    def record_repair(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        inventory_item_id: uuid.UUID,
        repaired_durability: int,
        cost_gold: int,
    ) -> RepairHistory:
        record = RepairHistory(
            user_id=user_id,
            inventory_item_id=inventory_item_id,
            repaired_durability=max(0, repaired_durability),
            cost_gold=max(0, cost_gold),
        )
        uow.db.add(record)
        return record

    def list_repair_history(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: Optional[uuid.UUID] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[RepairHistory], int]:
        filters = [RepairHistory.user_id == user_id]
        if item_id is not None:
            filters.append(RepairHistory.inventory_item_id == item_id)

        total = int(
            uow.db.execute(
                select(func.count(RepairHistory.id)).where(*filters)
            ).scalar()
            or 0
        )
        rows = list(
            uow.db.execute(
                select(RepairHistory)
                .where(*filters)
                .order_by(RepairHistory.repaired_at.desc(), RepairHistory.id.desc())
                .offset(max(0, offset))
                .limit(max(1, limit))
            )
            .scalars()
            .all()
        )
        return rows, total

    def list_trade_history(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: Optional[uuid.UUID] = None,
        role: str = "all",
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[TradeHistory], int]:
        if role == "sent":
            participant_filter = TradeHistory.sender_id == user_id
        elif role == "received":
            participant_filter = TradeHistory.receiver_id == user_id
        else:
            participant_filter = or_(
                TradeHistory.sender_id == user_id,
                TradeHistory.receiver_id == user_id,
            )

        filters = [participant_filter]
        if item_id is not None:
            filters.append(TradeHistory.inventory_item_id == item_id)

        total = int(
            uow.db.execute(
                select(func.count(TradeHistory.id)).where(*filters)
            ).scalar()
            or 0
        )
        rows = list(
            uow.db.execute(
                select(TradeHistory)
                .where(*filters)
                .order_by(TradeHistory.traded_at.desc(), TradeHistory.id.desc())
                .offset(max(0, offset))
                .limit(max(1, limit))
            )
            .scalars()
            .all()
        )
        return rows, total
