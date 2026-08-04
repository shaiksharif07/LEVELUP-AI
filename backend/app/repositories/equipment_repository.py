"""Repository for managing inventory items, equipment loadouts, and item templates."""

import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.equipment import Equipment, EquipmentSlot, ItemTemplate, Loadout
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
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, slot: EquipmentSlot, loadout_id: Optional[uuid.UUID] = None
    ) -> Optional[InventoryItem]:
        pass

    @abstractmethod
    def list_equipped_items(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, loadout_id: Optional[uuid.UUID] = None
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

    @abstractmethod
    def get_loadout_by_id(
        self, uow: AbstractUnitOfWork, loadout_id: uuid.UUID
    ) -> Optional[Loadout]:
        pass

    @abstractmethod
    def get_user_default_loadout(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Optional[Loadout]:
        pass

    @abstractmethod
    def list_user_loadouts(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[Loadout]:
        pass

    @abstractmethod
    def save_loadout(
        self, uow: AbstractUnitOfWork, loadout: Loadout
    ) -> Loadout:
        pass

    @abstractmethod
    def save_equipment_slot(
        self, uow: AbstractUnitOfWork, equipment: Equipment
    ) -> Equipment:
        pass


class SQLAlchemyEquipmentRepository(EquipmentRepository):
    """SQLAlchemy implementation of EquipmentRepository."""

    def get_item_by_id(
        self, uow: AbstractUnitOfWork, item_id: uuid.UUID
    ) -> Optional[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.id == item_id,
            InventoryItem.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def list_user_inventory(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_type: Optional[ItemType] = None
    ) -> List[InventoryItem]:
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.deleted_at.is_(None),
        )
        if item_type:
            stmt = stmt.where(InventoryItem.item_type == item_type)
        stmt = stmt.order_by(InventoryItem.acquired_at.desc())
        return list(uow.db.execute(stmt).scalars().all())

    def get_equipped_item_in_slot(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, slot: EquipmentSlot, loadout_id: Optional[uuid.UUID] = None
    ) -> Optional[InventoryItem]:
        if loadout_id:
            stmt = select(Equipment).where(
                Equipment.user_id == user_id,
                Equipment.loadout_id == loadout_id,
                Equipment.slot == slot,
            )
            eq = uow.db.execute(stmt).scalars().first()
            if eq and eq.inventory_item_id:
                return self.get_item_by_id(uow, eq.inventory_item_id)
            return None

        # Fallback to checking InventoryItem.is_equipped and properties slot for backward compatibility
        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.is_equipped.is_(True),
            InventoryItem.deleted_at.is_(None),
        )
        items = uow.db.execute(stmt).scalars().all()
        slot_val = slot.value if hasattr(slot, "value") else str(slot)
        for item in items:
            props = item.properties or {}
            if props.get("slot") == slot_val:
                return item
        return None

    def list_equipped_items(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, loadout_id: Optional[uuid.UUID] = None
    ) -> List[InventoryItem]:
        if loadout_id:
            stmt = select(Equipment).where(
                Equipment.user_id == user_id,
                Equipment.loadout_id == loadout_id,
            )
            eqs = uow.db.execute(stmt).scalars().all()
            item_ids = [eq.inventory_item_id for eq in eqs if eq.inventory_item_id is not None]
            if not item_ids:
                return []
            item_stmt = select(InventoryItem).where(
                InventoryItem.id.in_(item_ids),
                InventoryItem.deleted_at.is_(None),
            )
            return list(uow.db.execute(item_stmt).scalars().all())

        stmt = select(InventoryItem).where(
            InventoryItem.user_id == user_id,
            InventoryItem.is_equipped.is_(True),
            InventoryItem.deleted_at.is_(None),
        )
        return list(uow.db.execute(stmt).scalars().all())

    def get_item_template_by_id(
        self, uow: AbstractUnitOfWork, template_id: uuid.UUID
    ) -> Optional[ItemTemplate]:
        stmt = select(ItemTemplate).where(
            ItemTemplate.id == template_id,
            ItemTemplate.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def get_item_template_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[ItemTemplate]:
        stmt = select(ItemTemplate).where(
            ItemTemplate.name == name,
            ItemTemplate.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def save_inventory_item(
        self, uow: AbstractUnitOfWork, item: InventoryItem
    ) -> InventoryItem:
        uow.db.add(item)
        return item

    def get_loadout_by_id(
        self, uow: AbstractUnitOfWork, loadout_id: uuid.UUID
    ) -> Optional[Loadout]:
        stmt = select(Loadout).where(
            Loadout.id == loadout_id,
            Loadout.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def get_user_default_loadout(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Optional[Loadout]:
        stmt = select(Loadout).where(
            Loadout.user_id == user_id,
            Loadout.is_default.is_(True),
            Loadout.deleted_at.is_(None),
        )
        return uow.db.execute(stmt).scalars().first()

    def list_user_loadouts(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[Loadout]:
        stmt = select(Loadout).where(
            Loadout.user_id == user_id,
            Loadout.deleted_at.is_(None),
        ).order_by(Loadout.is_default.desc(), Loadout.name.asc())
        return list(uow.db.execute(stmt).scalars().all())

    def save_loadout(
        self, uow: AbstractUnitOfWork, loadout: Loadout
    ) -> Loadout:
        uow.db.add(loadout)
        return loadout

    def save_equipment_slot(
        self, uow: AbstractUnitOfWork, equipment: Equipment
    ) -> Equipment:
        uow.db.add(equipment)
        return equipment
