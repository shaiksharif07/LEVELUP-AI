"""Value Objects, Enums, and Core Types for Sprint 6 Inventory & Equipment 2.0."""

from dataclasses import dataclass, asdict
from enum import Enum
from typing import Any, Dict, Optional


class ItemCategory(str, Enum):
    """Broad categories for items in LEVELUP AI."""

    WEAPON = "weapon"
    ARMOR = "armor"
    ACCESSORY = "accessory"
    CONSUMABLE = "consumable"
    MATERIAL = "material"
    QUEST_ITEM = "quest_item"


class ContainerType(str, Enum):
    """Supported inventory container types."""

    PLAYER_INVENTORY = "player_inventory"
    VAULT = "vault"
    GUILD_STORAGE = "guild_storage"
    MAILBOX = "mailbox"
    TEMPORARY_LOOT = "temporary_loot"
    SHOP_BUYBACK = "shop_buyback"
    QUEST_STORAGE = "quest_storage"


class ContainerVisibility(str, Enum):
    """Container access permissions."""

    PRIVATE = "private"
    PARTY = "party"
    GUILD = "guild"
    PUBLIC = "public"


class BoundStatus(str, Enum):
    """Item binding classification."""

    UNBOUND = "UNBOUND"
    BOUND_ON_PICKUP = "BOUND_ON_PICKUP"
    BOUND_ON_EQUIP = "BOUND_ON_EQUIP"
    SOULBOUND = "SOULBOUND"
    ACCOUNT_BOUND = "ACCOUNT_BOUND"
    QUEST_BOUND = "QUEST_BOUND"


@dataclass
class ItemStats:
    """Pure domain value object holding comprehensive combat and utility item attributes."""

    attack: int = 0
    magic_attack: int = 0
    defense: int = 0
    magic_defense: int = 0
    health: int = 0
    mana: int = 0
    energy: int = 0
    critical_chance: float = 0.0
    critical_damage: float = 0.0
    attack_speed: float = 0.0
    movement_speed: float = 0.0
    weight: float = 1.0
    max_durability: int = 100

    def to_dict(self) -> Dict[str, Any]:
        """Serialize value object attributes into JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "ItemStats":
        """Deserialize dictionary payload into strongly-typed ItemStats value object."""
        if not data:
            return cls()
        valid_fields = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)
