import uuid
from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import func, select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.dungeon import DungeonRaid, DungeonRaidStatus


class DungeonRaidRepository(ABC):
    @abstractmethod
    def get_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[DungeonRaid]:  # pragma: no cover
        pass

    @abstractmethod
    def find_active_raid_by_hunter(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID
    ) -> Optional[DungeonRaid]:  # pragma: no cover
        pass

    @abstractmethod
    def find_expired_raids(
        self, uow: AbstractUnitOfWork, threshold_time: datetime
    ) -> List[DungeonRaid]:  # pragma: no cover
        pass

    @abstractmethod
    def list_by_hunter(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, page: int, page_size: int
    ) -> Tuple[List[DungeonRaid], int]:  # pragma: no cover
        pass

    @abstractmethod
    def save(self, uow: AbstractUnitOfWork, raid: DungeonRaid) -> DungeonRaid:  # pragma: no cover
        pass


class SQLAlchemyDungeonRaidRepository(DungeonRaidRepository):
    def get_by_id(self, uow: AbstractUnitOfWork, id: uuid.UUID) -> Optional[DungeonRaid]:
        return uow.db.get(DungeonRaid, id)

    def find_active_raid_by_hunter(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID
    ) -> Optional[DungeonRaid]:
        stmt = select(DungeonRaid).where(
            DungeonRaid.hunter_id == hunter_id,
            DungeonRaid.status == DungeonRaidStatus.ACTIVE,
        )
        return uow.db.execute(stmt).scalars().first()

    def find_expired_raids(
        self, uow: AbstractUnitOfWork, threshold_time: datetime
    ) -> List[DungeonRaid]:
        stmt = select(DungeonRaid).where(
            DungeonRaid.status == DungeonRaidStatus.ACTIVE,
            DungeonRaid.expires_at < threshold_time,
        )
        return list(uow.db.execute(stmt).scalars().all())

    def list_by_hunter(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, page: int, page_size: int
    ) -> Tuple[List[DungeonRaid], int]:
        # Count total
        count_stmt = select(func.count()).select_from(DungeonRaid).where(
            DungeonRaid.hunter_id == hunter_id
        )
        total = uow.db.execute(count_stmt).scalar_one()

        # Fetch items
        stmt = (
            select(DungeonRaid)
            .where(DungeonRaid.hunter_id == hunter_id)
            .order_by(DungeonRaid.started_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(uow.db.execute(stmt).scalars().all())
        return items, total

    def save(self, uow: AbstractUnitOfWork, raid: DungeonRaid) -> DungeonRaid:
        uow.db.add(raid)
        return raid
