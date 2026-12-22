"""ItemTemplate prototype catalog repository interfaces and SQLAlchemy implementations."""

import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.equipment import EquipmentSlot, HunterRank, ItemTemplate, Rarity
from app.models.item import ItemCategory


class ItemRepository(ABC):
    """Abstract interface for ItemTemplate catalog persistence."""

    @abstractmethod
    def get_by_id(self, uow: AbstractUnitOfWork, template_id: uuid.UUID) -> Optional[ItemTemplate]:
        pass

    @abstractmethod
    def get_by_name(self, uow: AbstractUnitOfWork, name: str) -> Optional[ItemTemplate]:
        pass

    @abstractmethod
    def list_templates(
        self,
        uow: AbstractUnitOfWork,
        category: Optional[ItemCategory] = None,
        rarity: Optional[Rarity] = None,
        slot: Optional[EquipmentSlot] = None,
        rank_requirement: Optional[HunterRank] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[ItemTemplate]:
        pass

    @abstractmethod
    def count_templates(
        self,
        uow: AbstractUnitOfWork,
        category: Optional[ItemCategory] = None,
        rarity: Optional[Rarity] = None,
        slot: Optional[EquipmentSlot] = None,
        rank_requirement: Optional[HunterRank] = None,
        search: Optional[str] = None,
    ) -> int:
        pass

    @abstractmethod
    def save(self, uow: AbstractUnitOfWork, template: ItemTemplate) -> ItemTemplate:
        pass

    @abstractmethod
    def delete(self, uow: AbstractUnitOfWork, template_id: uuid.UUID) -> bool:
        pass


class SQLAlchemyItemRepository(ItemRepository):
    """SQLAlchemy implementation of ItemRepository."""

    def get_by_id(self, uow: AbstractUnitOfWork, template_id: uuid.UUID) -> Optional[ItemTemplate]:
        stmt = select(ItemTemplate).where(
            ItemTemplate.id == template_id,
            ItemTemplate.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def get_by_name(self, uow: AbstractUnitOfWork, name: str) -> Optional[ItemTemplate]:
        stmt = select(ItemTemplate).where(
            ItemTemplate.name == name,
            ItemTemplate.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def _apply_filters(
        self,
        stmt,
        category: Optional[ItemCategory] = None,
        rarity: Optional[Rarity] = None,
        slot: Optional[EquipmentSlot] = None,
        rank_requirement: Optional[HunterRank] = None,
        search: Optional[str] = None,
    ):
        stmt = stmt.where(ItemTemplate.deleted_at.is_(None))
        if category:
            stmt = stmt.where(ItemTemplate.category == category)
        if rarity:
            stmt = stmt.where(ItemTemplate.rarity == rarity)
        if slot:
            stmt = stmt.where(ItemTemplate.slot == slot)
        if rank_requirement:
            stmt = stmt.where(ItemTemplate.rank_requirement == rank_requirement)
        if search:
            stmt = stmt.where(ItemTemplate.name.ilike(f"%{search}%"))
        return stmt

    def list_templates(
        self,
        uow: AbstractUnitOfWork,
        category: Optional[ItemCategory] = None,
        rarity: Optional[Rarity] = None,
        slot: Optional[EquipmentSlot] = None,
        rank_requirement: Optional[HunterRank] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[ItemTemplate]:
        stmt = self._apply_filters(
            select(ItemTemplate),
            category=category,
            rarity=rarity,
            slot=slot,
            rank_requirement=rank_requirement,
            search=search,
        )
        stmt = stmt.order_by(ItemTemplate.name.asc()).limit(limit).offset(offset)
        return list(uow.db.execute(stmt).scalars().all())

    def count_templates(
        self,
        uow: AbstractUnitOfWork,
        category: Optional[ItemCategory] = None,
        rarity: Optional[Rarity] = None,
        slot: Optional[EquipmentSlot] = None,
        rank_requirement: Optional[HunterRank] = None,
        search: Optional[str] = None,
    ) -> int:
        stmt = self._apply_filters(
            select(func.count(ItemTemplate.id)),
            category=category,
            rarity=rarity,
            slot=slot,
            rank_requirement=rank_requirement,
            search=search,
        )
        return int(uow.db.execute(stmt).scalar() or 0)

    def save(self, uow: AbstractUnitOfWork, template: ItemTemplate) -> ItemTemplate:
        uow.db.add(template)
        return template

    def delete(self, uow: AbstractUnitOfWork, template_id: uuid.UUID) -> bool:
        template = self.get_by_id(uow, template_id)
        if template:
            template.deleted_at = datetime.now(timezone.utc)
            uow.db.add(template)
            return True
        return False
