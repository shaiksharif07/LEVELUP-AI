"""Loot service for generating and persisting item drops post dungeon clear / quest completion."""

import logging
import uuid
from typing import List, Optional

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.loot_engine import LootEngine
from app.models.equipment import Rarity
from app.models.user import InventoryItem
from app.repositories.equipment_repository import EquipmentRepository
from app.repositories.loot_repository import LootRepository
from app.schemas.equipment import LootDropItemSchema, LootDropResponse

logger = logging.getLogger(__name__)


class LootService:
    """Service handling loot generation and inventory granting."""

    def __init__(
        self,
        loot_repository: LootRepository,
        equipment_repository: EquipmentRepository,
        loot_engine: Optional[LootEngine] = None,
    ) -> None:
        self.loot_repository = loot_repository
        self.equipment_repository = equipment_repository
        self.engine = loot_engine or LootEngine()

    def generate_and_grant_loot(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        loot_table_id: uuid.UUID,
        source: str = "dungeon_clear",
        streak_multiplier: float = 1.0,
    ) -> LootDropResponse:
        """Roll loot table and persist dropped item instances into user inventory."""
        with uow:
            loot_table = self.loot_repository.get_loot_table_by_id(uow, loot_table_id)
            if not loot_table:
                logger.warning(f"Loot table {loot_table_id} not found. Returning empty loot drop.")
                return LootDropResponse(hunter_id=user_id, source=source, dropped_items=[])

            result = self.engine.roll_loot(loot_table=loot_table, streak_multiplier=streak_multiplier)

            dropped_schemas: List[LootDropItemSchema] = []

            for drop_item in result.data or []:
                template = drop_item.rule.item_template
                if not template:
                    continue

                # Create inventory item entity
                inventory_item = InventoryItem(
                    user_id=user_id,
                    item_name=template.name,
                    item_type=template.item_type,
                    quantity=drop_item.quantity,
                    rarity=template.rarity.value if hasattr(template.rarity, "value") else str(template.rarity),
                    power_bonus=template.base_power_bonus,
                    is_equipped=False,
                    properties={
                        "template_id": str(template.id),
                        "rank_requirement": template.rank_requirement.value,
                        "level_requirement": template.level_requirement,
                        "stat_modifiers": template.stat_modifiers,
                    },
                )
                self.equipment_repository.save_inventory_item(uow, inventory_item)

                rarity_enum = template.rarity if isinstance(template.rarity, Rarity) else Rarity.COMMON
                dropped_schemas.append(
                    LootDropItemSchema(
                        item_template_id=template.id,
                        name=template.name,
                        item_type=template.item_type,
                        rarity=rarity_enum,
                        quantity=drop_item.quantity,
                    )
                )

            logger.info(f"Granted {len(dropped_schemas)} loot drop items to Hunter {user_id} from {source}.")
            return LootDropResponse(hunter_id=user_id, source=source, dropped_items=dropped_schemas)
