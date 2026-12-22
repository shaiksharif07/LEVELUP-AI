"""Loot service for server-authoritative loot rolls, idempotent claims, and history."""

import logging
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy.exc import IntegrityError

from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.loot_engine import LootEngine
from app.models.equipment import LootClaim, LootTable, Rarity
from app.models.item import ItemCategory
from app.models.user import HunterRank, InventoryItem, ItemType, Profile
from app.policies.equipment_policy import EquipmentPolicy
from app.repositories.equipment_repository import EquipmentRepository
from app.repositories.loot_repository import LootRepository
from app.schemas.equipment import LootDropItemSchema, LootDropResponse
from app.schemas.loot import LootClaimResponse, LootRollResponse, LootRolledItemSchema

logger = logging.getLogger(__name__)


def _infer_category(item_type: ItemType) -> ItemCategory:
    if item_type == ItemType.WEAPON:
        return ItemCategory.WEAPON
    if item_type == ItemType.ARMOR:
        return ItemCategory.ARMOR
    if item_type == ItemType.ARTIFACT:
        return ItemCategory.ACCESSORY
    if item_type == ItemType.CONSUMABLE:
        return ItemCategory.CONSUMABLE
    if item_type == ItemType.QUEST_ITEM:
        return ItemCategory.QUEST_ITEM
    return ItemCategory.MATERIAL


class LootService:
    """Service handling trusted server-side loot generation, claiming, and history."""

    def __init__(
        self,
        loot_repository: LootRepository,
        equipment_repository: EquipmentRepository,
        loot_engine: Optional[LootEngine] = None,
    ) -> None:
        self.loot_repository = loot_repository
        self.equipment_repository = equipment_repository
        self.engine = loot_engine or LootEngine()

    def _validate_loot_table_access(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, loot_table_id: uuid.UUID
    ) -> Tuple[LootTable, Profile]:
        loot_table = self.loot_repository.get_loot_table_by_id(uow, loot_table_id)
        if not loot_table:
            raise NotFoundException("Loot table not found.", code="LOOT_TABLE_NOT_FOUND")

        profile = uow.db.get(Profile, user_id)
        if not profile:
            raise NotFoundException("Hunter profile not found.", code="PROFILE_NOT_FOUND")

        try:
            hunter_rank = HunterRank(profile.rank)
            required_rank = HunterRank(loot_table.rank_requirement)
            if EquipmentPolicy.RANK_VALUES.get(hunter_rank, 1) < EquipmentPolicy.RANK_VALUES.get(
                required_rank, 1
            ):
                raise ForbiddenException(
                    f"Requires Rank {required_rank.value} or higher for this loot table.",
                    code="INSUFFICIENT_RANK",
                )
        except ValueError:
            pass

        return loot_table, profile

    def _server_streak_multiplier(self, profile: Profile) -> float:
        """Compute bounded server-side streak multiplier; never trusts client input."""
        return round(1.0 + min(max(profile.streak, 0), 30) * 0.01, 2)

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

                inventory_item = InventoryItem(
                    user_id=user_id,
                    template_id=template.id,
                    item_name=template.name,
                    item_type=template.item_type,
                    category=template.category or _infer_category(template.item_type),
                    quantity=drop_item.quantity,
                    rarity=template.rarity.value if hasattr(template.rarity, "value") else str(template.rarity),
                    power_bonus=template.base_power_bonus,
                    weight=template.weight,
                    max_durability=template.max_durability,
                    current_durability=template.max_durability,
                    is_equipped=False,
                    acquired_source=f"loot:{source}"[:100],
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

    def roll_loot(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        loot_table_id: uuid.UUID,
        source: str = "dungeon_clear",
    ) -> LootRollResponse:
        """Perform a trusted server-side loot roll preview (no items granted)."""
        with uow:
            loot_table, profile = self._validate_loot_table_access(uow, user_id, loot_table_id)
            streak_mult = self._server_streak_multiplier(profile)
            result = self.engine.roll_loot(loot_table=loot_table, streak_multiplier=streak_mult)

            rolled_schemas: List[LootRolledItemSchema] = []
            for drop_item in result.data or []:
                template = drop_item.rule.item_template
                if not template:
                    continue
                rarity_enum = template.rarity if isinstance(template.rarity, Rarity) else Rarity.COMMON
                rolled_schemas.append(
                    LootRolledItemSchema(
                        item_template_id=template.id,
                        name=template.name,
                        item_type=template.item_type,
                        rarity=rarity_enum,
                        quantity=drop_item.quantity,
                        affixes=drop_item.procedural_affixes,
                    )
                )

            self.loot_repository.record_audit_event(
                uow=uow,
                user_id=user_id,
                event_type="LOOT_ROLLED",
                details=f"roll:{loot_table.id}:{source}:{len(rolled_schemas)}",
            )

            return LootRollResponse(
                hunter_id=user_id,
                loot_table_id=loot_table.id,
                loot_table_name=loot_table.name,
                required_rank=loot_table.rank_requirement,
                source=source,
                rolled_items=rolled_schemas,
                rolled_at=datetime.now(timezone.utc),
            )

    def claim_loot(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        loot_table_id: uuid.UUID,
        idempotency_key: str,
        source: str = "dungeon_clear",
    ) -> LootClaimResponse:
        """Atomically and idempotently roll & grant loot using the dedicated loot_claims ledger."""
        claim_marker = f"claim:{idempotency_key}:{loot_table_id}"
        with uow:
            loot_table, profile = self._validate_loot_table_access(uow, user_id, loot_table_id)

            if self.loot_repository.get_loot_claim(uow, user_id, idempotency_key) is not None:
                raise ConflictException(
                    "Loot has already been claimed for this idempotency key.",
                    code="LOOT_ALREADY_CLAIMED",
                )

            # Reserve the unique (user_id, idempotency_key) claim row first so concurrent
            # transactions fail atomically via IntegrityError before granting any items.
            claim = LootClaim(
                user_id=user_id,
                loot_table_id=loot_table.id,
                idempotency_key=idempotency_key,
                source=source[:60],
                claimed_item_ids=[],
            )
            try:
                self.loot_repository.save_loot_claim(uow, claim)
            except IntegrityError:
                uow.rollback()
                raise ConflictException(
                    "Loot has already been claimed for this idempotency key.",
                    code="LOOT_ALREADY_CLAIMED",
                )

            streak_mult = self._server_streak_multiplier(profile)
            result = self.engine.roll_loot(loot_table=loot_table, streak_multiplier=streak_mult)

            claimed_schemas: List[LootRolledItemSchema] = []
            claimed_item_ids: List[uuid.UUID] = []

            for drop_item in result.data or []:
                template = drop_item.rule.item_template
                if not template:
                    continue

                inventory_item = InventoryItem(
                    user_id=user_id,
                    template_id=template.id,
                    item_name=template.name,
                    item_type=template.item_type,
                    category=template.category or _infer_category(template.item_type),
                    quantity=drop_item.quantity,
                    rarity=template.rarity.value if hasattr(template.rarity, "value") else str(template.rarity),
                    power_bonus=template.base_power_bonus,
                    weight=template.weight,
                    max_durability=template.max_durability,
                    current_durability=template.max_durability,
                    is_equipped=False,
                    acquired_source=f"loot:{source}"[:100],
                    tags={
                        "idempotency_key": idempotency_key,
                        "loot_table_id": str(loot_table.id),
                    },
                    properties={
                        "template_id": str(template.id),
                        "rank_requirement": template.rank_requirement.value,
                        "level_requirement": template.level_requirement,
                        "stat_modifiers": template.stat_modifiers,
                        "rolled_affixes": drop_item.procedural_affixes,
                    },
                )
                self.equipment_repository.save_inventory_item(uow, inventory_item)
                uow.flush()
                claimed_item_ids.append(inventory_item.id)

                rarity_enum = template.rarity if isinstance(template.rarity, Rarity) else Rarity.COMMON
                claimed_schemas.append(
                    LootRolledItemSchema(
                        item_template_id=template.id,
                        name=template.name,
                        item_type=template.item_type,
                        rarity=rarity_enum,
                        quantity=drop_item.quantity,
                        affixes=drop_item.procedural_affixes,
                    )
                )

            claim.claimed_item_ids = [str(cid) for cid in claimed_item_ids]
            uow.db.add(claim)

            self.loot_repository.record_audit_event(
                uow=uow,
                user_id=user_id,
                event_type="LOOT_CLAIMED",
                details=claim_marker,
            )

            return LootClaimResponse(
                hunter_id=user_id,
                loot_table_id=loot_table.id,
                idempotency_key=idempotency_key,
                source=source,
                claimed_items=claimed_schemas,
                claimed_item_ids=claimed_item_ids,
                claimed_at=claim.claimed_at,
            )

    def get_loot_history(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[InventoryItem], int]:
        """Retrieve paginated loot acquisition history for the authenticated hunter."""
        offset = (page - 1) * page_size
        with uow:
            items = self.loot_repository.list_loot_history(
                uow=uow, user_id=user_id, limit=page_size, offset=offset
            )
            total = self.loot_repository.count_loot_history(uow=uow, user_id=user_id)
            return items, total
