"""Repository module exports."""

from app.repositories.auth_repository import UserRepository
from app.repositories.container_repository import (
    ContainerRepository,
    SQLAlchemyContainerRepository,
)
from app.repositories.equipment_repository import (
    EquipmentRepository,
    SQLAlchemyEquipmentRepository,
)
from app.repositories.inventory_repository import (
    InventoryRepository,
    SQLAlchemyInventoryRepository,
)
from app.repositories.item_repository import ItemRepository, SQLAlchemyItemRepository
from app.repositories.loot_repository import LootRepository, SQLAlchemyLootRepository
from app.repositories.profile_repository import (
    ProfileRepository,
    SQLAlchemyProfileRepository,
)

__all__ = [
    "UserRepository",
    "ContainerRepository",
    "SQLAlchemyContainerRepository",
    "EquipmentRepository",
    "SQLAlchemyEquipmentRepository",
    "InventoryRepository",
    "SQLAlchemyInventoryRepository",
    "ItemRepository",
    "SQLAlchemyItemRepository",
    "LootRepository",
    "SQLAlchemyLootRepository",
    "ProfileRepository",
    "SQLAlchemyProfileRepository",
]
