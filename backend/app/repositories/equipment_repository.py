"""Repository for managing inventory items, equipment loadouts, and item templates."""

import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.equipment import EquipmentSlot, ItemTemplate
from app.models.user import InventoryItem, ItemType


class EquipmentRepository(ABC):
    """Abstract interface for Equipment and Inventory item persistence."""

    @abstractmethod
    def get_item_by_id(
        self, uow: AbstractUnitOfWork, item_id: uuid.UUID
    ) -> Optional[InventoryItem]:
        pass

    @abstractmethod
    def list_user_inventory(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_type: Optional[ItemType] = None
    ) -> List[InventoryItem]:
        pass

    @abstractmethod
    def get_equipped_item_in_slot(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, slot: EquipmentSlot
    ) -> Optional[InventoryItem]:
        pass

    @abstractmethod
    def list_equipped_items(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[InventoryItem]:
        pass

    @abstractmethod
    def get_item_template_by_id(
        self, uow: AbstractUnitOfWork, template_id: uuid.UUID
    ) -> Optional[ItemTemplate]:
        pass

    @abstractmethod
    def get_item_template_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[ItemTemplate]:
        pass

    @abstractmethod
    def save_inventory_item(
        self, uow: AbstractUnitOfWork, item: InventoryItem
    ) -> InventoryItem:
        pass


class SQLAlchemyEquipmentRepository(EquipmentRepository):
    """SQLAlchemy implementation of EquipmentRepository."""

    def get_item_by_id(
        self, uow: AbstractUnitOfWork, item_id: uuid.UUID
    ) -> Optional[InventoryItem]:
        return uow.db.get(InventoryItem, item_id)

    def list_user_inventory(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_type: Optional[ItemType] = None
    ) -> List[InventoryItem]:
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id)
        if item_type:
            stmt = stmt.where(InventoryItem.item_type == item_type)
        stmt = stmt.order_by(InventoryItem.acquired_at.desc())
        return list(uow.db.execute(stmt).scalars().all())

    def get_equipped_item_in_slot(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, slot: EquipmentSlot
    ) -> Optional[InventoryItem]:
        # Filter for user, is_equipped=True, and properties JSON containing 'slot': slot.value
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.is_equipped.is_(True),
        )
        items = uow.db.execute(stmt).scalars().all()
        for item in items:
            props = item.properties or {}
            if props.get("slot") == slot.value:
                return item
        return None

    def list_equipped_items(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.is_equipped.is_(True),
        )
        return list(uow.db.execute(stmt).scalars().all())

    def get_item_template_by_id(
        self, uow: AbstractUnitOfWork, template_id: uuid.UUID
    ) -> Optional[ItemTemplate]:
        return uow.db.get(ItemTemplate, template_id)

    def get_item_template_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[ItemTemplate]:
        stmt = select(ItemTemplate).where(ItemTemplate.name == name)
        return uow.db.execute(stmt).scalars().first()

    def save_inventory_item(
        self, uow: AbstractUnitOfWork, item: InventoryItem
    ) -> InventoryItem:
        uow.db.add(item)
        uow.db.flush()
        return item
