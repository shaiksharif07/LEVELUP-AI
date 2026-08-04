"""ItemTemplate prototype catalog repository interfaces and SQLAlchemy implementations."""

import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.equipment import ItemTemplate, Rarity, EquipmentSlot, HunterRank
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
        limit: int = 100,
        offset: int = 0,
    ) -> List[ItemTemplate]:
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

    def list_templates(
        self,
        uow: AbstractUnitOfWork,
        category: Optional[ItemCategory] = None,
        rarity: Optional[Rarity] = None,
        slot: Optional[EquipmentSlot] = None,
        rank_requirement: Optional[HunterRank] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[ItemTemplate]:
        stmt = select(ItemTemplate).where(ItemTemplate.deleted_at.is_(None))

        if category:
            stmt = stmt.where(ItemTemplate.category == category)
        if rarity:
            stmt = stmt.where(ItemTemplate.rarity == rarity)
        if slot:
            stmt = stmt.where(ItemTemplate.slot == slot)
        if rank_requirement:
            stmt = stmt.where(ItemTemplate.rank_requirement == rank_requirement)

        stmt = stmt.order_by(ItemTemplate.name.asc()).limit(limit).offset(offset)
        return list(uow.db.execute(stmt).scalars().all())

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
