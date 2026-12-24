"""Equipment & Inventory Service orchestrating loadouts, swaps, item usage, and stat aggregation."""

import logging
import uuid
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.durability_engine import DurabilityEngine
from app.engines.equipment_engine import EquipmentEngine
from app.models.equipment import ConsumableEffectType, Equipment, EquipmentSlot, Loadout
from app.models.hunter import AttributeType
from app.models.user import HunterAttribute, InventoryItem, ItemType, Profile
from app.policies.equipment_policy import EquipmentPolicy
from app.repositories.equipment_repository import EquipmentRepository
from app.repositories.hunter_attribute_repository import (
    SQLAlchemyHunterAttributeRepository,
)
from app.schemas.equipment import (
    ConsumableUsageResultSchema,
    EquipmentStatsResponse,
    EquippedItemSlotDetail,
    EquippedLoadoutResponse,
    InventoryItemSchema,
    LoadoutResponse,
    SwapEquipmentResponse,
)

logger = logging.getLogger(__name__)


class EquipmentCommandService:
    """Service handling mutation commands for equipment loadouts and consumables."""

    def __init__(
        self,
        equipment_repository: EquipmentRepository,
        equipment_engine: Optional[EquipmentEngine] = None,
        equipment_policy: Optional[EquipmentPolicy] = None,
    ) -> None:
        self.equipment_repository = equipment_repository
        self.engine = equipment_engine or EquipmentEngine()
        self.policy = equipment_policy or EquipmentPolicy()

    def _get_owned_loadout(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, loadout_id: uuid.UUID
    ) -> Loadout:
        loadout = self.equipment_repository.get_loadout_by_id(uow, loadout_id)
        if not loadout:
            raise NotFoundException("Loadout not found.", code="LOADOUT_NOT_FOUND")
        if loadout.user_id != user_id:
            raise ForbiddenException(
                "You do not have permission to access this loadout.", code="LOADOUT_ACCESS_DENIED"
            )
        return loadout

    def _validate_required_attributes(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item: InventoryItem
    ) -> None:
        props = item.properties or {}
        req_attrs = props.get("required_attributes")
        if not isinstance(req_attrs, dict) or not req_attrs:
            return

        # Read canonical hunter_attribute_records first (DEF-09), falling back to legacy table
        attr_repo = SQLAlchemyHunterAttributeRepository()
        canonical_rows = attr_repo.list_attributes_for_user(uow, user_id)
        user_attrs = {rec.attribute_type.value.lower(): rec.final_value for rec in canonical_rows}

        legacy_rows = uow.db.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user_id)
        ).scalars().all()
        for row in legacy_rows:
            key = row.name.lower()
            if key not in user_attrs or row.current_value > user_attrs[key]:
                user_attrs[key] = row.current_value

        for stat_name, required_value in req_attrs.items():
            if not isinstance(required_value, (int, float)):
                continue
            current_value = user_attrs.get(str(stat_name).lower(), 0)
            if current_value < required_value:
                raise ForbiddenException(
                    f"Requires {stat_name} {int(required_value)} or higher to equip. Current: {current_value}.",
                    code="INSUFFICIENT_ATTRIBUTE",
                )

    def _upsert_loadout_slot(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        loadout_id: uuid.UUID,
        slot: EquipmentSlot,
        inventory_item_id: Optional[uuid.UUID],
    ) -> None:
        stmt = select(Equipment).where(
            Equipment.user_id == user_id,
            Equipment.loadout_id == loadout_id,
            Equipment.slot == slot,
        )
        existing = uow.db.execute(stmt).scalars().first()
        if existing:
            existing.inventory_item_id = inventory_item_id
            self.equipment_repository.save_equipment_slot(uow, existing)
        else:
            slot_row = Equipment(
                user_id=user_id,
                loadout_id=loadout_id,
                slot=slot,
                inventory_item_id=inventory_item_id,
            )
            self.equipment_repository.save_equipment_slot(uow, slot_row)

    def _equip_item_internal(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        slot: EquipmentSlot,
        loadout_id: Optional[uuid.UUID] = None,
    ) -> Tuple[InventoryItem, Optional[InventoryItem]]:
        profile = uow.db.get(Profile, user_id)
        if not profile:
            raise NotFoundException("Hunter profile not found.", code="PROFILE_NOT_FOUND")

        sync_global = True
        if loadout_id is not None:
            loadout = self._get_owned_loadout(uow, user_id, loadout_id)
            sync_global = bool(loadout.is_default)

        item = self.equipment_repository.get_item_by_id(uow, item_id)
        if not item:
            raise NotFoundException("Inventory item not found.", code="ITEM_NOT_FOUND")
        if item.user_id != user_id:
            raise ForbiddenException(
                "Inventory item does not belong to user.", code="FORBIDDEN"
            )

        # Validate rank/level eligibility via EquipmentPolicy
        decision = self.policy.evaluate(context=profile, request=item)
        if not decision.granted:
            raise ForbiddenException(
                decision.reason or "Hunter is not qualified to equip this item.",
                code=decision.code or "EQUIPMENT_RESTRICTED",
            )

        # Validate attribute requirements if specified
        self._validate_required_attributes(uow, user_id, item)

        currently_in_slot = self.equipment_repository.get_equipped_item_in_slot(
            uow, user_id, slot, loadout_id=loadout_id
        )

        # Delegate state transition to EquipmentEngine (do not overwrite global item flags for non-default loadouts)
        result = self.engine.equip_item(
            item=item,
            target_slot=slot,
            currently_equipped_in_slot=currently_in_slot,
            sync_global_state=sync_global,
        )

        if not result.success or not result.data:
            raise ValidationException(
                result.primary_error or "Failed to equip item.",
                code=result.error_code or "INVALID_SLOT_TYPE",
            )

        payload = result.data
        unequipped = payload.unequipped_item
        if unequipped:
            self.equipment_repository.save_inventory_item(uow, unequipped)

        saved_item = self.equipment_repository.save_inventory_item(uow, payload.equipped_item)
        if loadout_id is not None:
            self._upsert_loadout_slot(uow, user_id, loadout_id, slot, saved_item.id)

        uow.collect_events(result.events)
        logger.info(f"Hunter {user_id} equipped item '{item.item_name}' into slot '{slot.value}'.")
        return saved_item, unequipped

    def equip_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        slot: EquipmentSlot,
        loadout_id: Optional[uuid.UUID] = None,
    ) -> InventoryItem:
        """Equip an item into a slot, resolving swaps and verifying policy requirements."""
        with uow:
            saved_item, _ = self._equip_item_internal(
                uow=uow, user_id=user_id, item_id=item_id, slot=slot, loadout_id=loadout_id
            )
            return saved_item

    def swap_equipment(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        slot: EquipmentSlot,
        loadout_id: Optional[uuid.UUID] = None,
    ) -> SwapEquipmentResponse:
        """Atomically swap an item into a slot and return both items plus recalculated stats."""
        with uow:
            equipped_item, unequipped_item = self._equip_item_internal(
                uow=uow, user_id=user_id, item_id=item_id, slot=slot, loadout_id=loadout_id
            )
            uow.flush()
            equipped_items = self.equipment_repository.list_equipped_items(
                uow, user_id, loadout_id=loadout_id
            )
            cumulative_stats = self.engine.calculate_cumulative_stats(
                equipped_items, trust_list=(loadout_id is not None)
            )
            return SwapEquipmentResponse(
                slot=slot,
                equipped_item=InventoryItemSchema.model_validate(equipped_item),
                unequipped_item=(
                    InventoryItemSchema.model_validate(unequipped_item)
                    if unequipped_item
                    else None
                ),
                total_equipment_power=cumulative_stats.get("power", 0),
                cumulative_stat_bonuses=cumulative_stats,
            )

    def unequip_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        slot: EquipmentSlot,
        loadout_id: Optional[uuid.UUID] = None,
    ) -> InventoryItem:
        """Unequip an item from an assigned equipment slot."""
        with uow:
            sync_global = True
            if loadout_id is not None:
                loadout = self._get_owned_loadout(uow, user_id, loadout_id)
                sync_global = bool(loadout.is_default)

            currently_in_slot = self.equipment_repository.get_equipped_item_in_slot(
                uow, user_id, slot, loadout_id=loadout_id
            )
            if not currently_in_slot:
                raise NotFoundException(
                    f"No item currently equipped in slot '{slot.value}'.",
                    code="SLOT_EMPTY",
                )

            result = self.engine.unequip_item(currently_in_slot, sync_global_state=sync_global)
            if not result.success or not result.data:
                raise ConflictException(
                    result.primary_error or "Failed to unequip item.",
                    code=result.error_code or "ITEM_NOT_EQUIPPED",
                )

            saved_item = self.equipment_repository.save_inventory_item(uow, result.data)
            if loadout_id is not None:
                self._upsert_loadout_slot(uow, user_id, loadout_id, slot, None)

            uow.collect_events(result.events)
            logger.info(f"Hunter {user_id} unequipped item from slot '{slot.value}'.")
            return saved_item

    def create_loadout(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        name: str,
        is_default: bool = False,
    ) -> Loadout:
        """Create a new named equipment loadout for a user."""
        with uow:
            existing_loadouts = self.equipment_repository.list_user_loadouts(uow, user_id)
            should_be_default = is_default or len(existing_loadouts) == 0
            if should_be_default:
                for ld in existing_loadouts:
                    if ld.is_default:
                        ld.is_default = False
                        self.equipment_repository.save_loadout(uow, ld)

            loadout = Loadout(
                user_id=user_id,
                name=name,
                is_default=should_be_default,
            )
            self.equipment_repository.save_loadout(uow, loadout)
            uow.flush()
            uow.refresh(loadout)
            return loadout

    def update_loadout(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        loadout_id: uuid.UUID,
        name: Optional[str] = None,
        is_default: Optional[bool] = None,
    ) -> Loadout:
        """Update a named equipment loadout owned by the user."""
        with uow:
            loadout = self._get_owned_loadout(uow, user_id, loadout_id)

            if name is not None:
                loadout.name = name

            if is_default is True:
                existing_loadouts = self.equipment_repository.list_user_loadouts(uow, user_id)
                for ld in existing_loadouts:
                    if ld.id != loadout.id and ld.is_default:
                        ld.is_default = False
                        self.equipment_repository.save_loadout(uow, ld)
                loadout.is_default = True
            elif is_default is False:
                loadout.is_default = False

            self.equipment_repository.save_loadout(uow, loadout)
            uow.flush()
            uow.refresh(loadout)
            return loadout

    def use_consumable(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        quantity: int = 1,
    ) -> ConsumableUsageResultSchema:
        """Process consumable potion or buff item usage."""
        if quantity <= 0:
            raise ValidationException("Quantity must be greater than zero.", code="INVALID_QUANTITY")

        with uow:
            item = self.equipment_repository.get_item_by_id(uow, item_id)
            if not item:
                raise NotFoundException("Consumable item not found in inventory.", code="ITEM_NOT_FOUND")
            if item.user_id != user_id:
                raise ForbiddenException("You do not have permission to use this item.", code="FORBIDDEN")

            if item.item_type != ItemType.CONSUMABLE:
                raise ValidationException(
                    f"Item '{item.item_name}' is not a consumable.",
                    code="INVALID_CONSUMABLE",
                )

            if item.quantity < quantity:
                raise ConflictException(
                    f"Insufficient quantity of '{item.item_name}'. Available: {item.quantity}.",
                    code="INSUFFICIENT_QUANTITY",
                )

            props = item.properties or {}
            effect_type_str = props.get("effect_type", ConsumableEffectType.STAT_BUFF.value)

            try:
                effect_type = ConsumableEffectType(effect_type_str)
            except ValueError:
                effect_type = ConsumableEffectType.STAT_BUFF

            effect_amount = int(props.get("effect_amount", 10)) * quantity
            item_name = item.item_name

            # Deduct quantity
            item.quantity -= quantity
            remaining_quantity = max(0, item.quantity)
            if item.quantity <= 0:
                uow.db.delete(item)
            else:
                self.equipment_repository.save_inventory_item(uow, item)

            # Apply effect to canonical hunter_attribute_records (DEF-09)
            profile = uow.db.get(Profile, user_id)
            if profile:
                target_stat_name = str(props.get("stat_name", "strength")).lower()
                try:
                    attr_enum = AttributeType(target_stat_name)
                    attr_repo = SQLAlchemyHunterAttributeRepository()
                    canonical_attr = attr_repo.get_attribute(uow, user_id, attr_enum)
                    if not canonical_attr:
                        attr_repo.initialize_default_attributes(uow, user_id)
                        canonical_attr = attr_repo.get_attribute(uow, user_id, attr_enum)
                    if canonical_attr:
                        canonical_attr.buff_bonus += effect_amount
                        attr_repo.save_attribute(uow, canonical_attr)
                except ValueError:
                    pass

                # Sync legacy HunterAttribute row if present for Release 1 compatibility
                stmt = select(HunterAttribute).where(
                    HunterAttribute.profile_id == user_id,
                    HunterAttribute.name == target_stat_name,
                )
                attr_row = uow.db.execute(stmt).scalars().first()
                if attr_row:
                    attr_row.current_value += effect_amount
                    uow.db.add(attr_row)

            return ConsumableUsageResultSchema(
                hunter_id=user_id,
                item_name=item_name,
                effect_type=effect_type,
                amount=effect_amount,
                remaining_quantity=remaining_quantity,
                message=(
                    f"Successfully used {quantity}x '{item_name}'. "
                    f"Applied {effect_type.value} (+{effect_amount})."
                ),
            )


class EquipmentQueryService:
    """Service handling read queries for equipment loadouts, stats, and user inventory."""

    def __init__(
        self,
        equipment_repository: EquipmentRepository,
        equipment_engine: Optional[EquipmentEngine] = None,
        durability_engine: Optional[DurabilityEngine] = None,
    ) -> None:
        self.equipment_repository = equipment_repository
        self.engine = equipment_engine or EquipmentEngine()
        self.durability_engine = durability_engine or DurabilityEngine()

    def _build_slot_details(
        self, equipped_items: List[InventoryItem]
    ) -> List[EquippedItemSlotDetail]:
        equipped_by_slot: Dict[str, InventoryItem] = {}
        for item in equipped_items:
            props = item.properties or {}
            slot_name = props.get("slot")
            if slot_name:
                equipped_by_slot[slot_name] = item

        slot_details: List[EquippedItemSlotDetail] = []
        for slot_enum in EquipmentSlot:
            item_in_slot = equipped_by_slot.get(slot_enum.value)
            item_schema = InventoryItemSchema.model_validate(item_in_slot) if item_in_slot else None
            slot_details.append(EquippedItemSlotDetail(slot=slot_enum, item=item_schema))
        return slot_details

    def _build_slot_details_for_loadout(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, loadout_id: uuid.UUID
    ) -> Tuple[List[EquippedItemSlotDetail], List[InventoryItem]]:
        stmt = select(Equipment).where(
            Equipment.user_id == user_id,
            Equipment.loadout_id == loadout_id,
        )
        eq_rows = uow.db.execute(stmt).scalars().all()
        by_slot: Dict[str, InventoryItem] = {}
        items: List[InventoryItem] = []
        for eq in eq_rows:
            if eq.inventory_item_id:
                item = self.equipment_repository.get_item_by_id(uow, eq.inventory_item_id)
                if item:
                    by_slot[eq.slot.value] = item
                    items.append(item)

        slot_details = [
            EquippedItemSlotDetail(
                slot=slot_enum,
                item=InventoryItemSchema.model_validate(by_slot[slot_enum.value])
                if slot_enum.value in by_slot
                else None,
            )
            for slot_enum in EquipmentSlot
        ]
        return slot_details, items

    def get_equipped_loadout(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, loadout_id: Optional[uuid.UUID] = None
    ) -> EquippedLoadoutResponse:
        """Retrieve all equipment slots and calculate cumulative stat bonuses."""
        if loadout_id is not None:
            loadout = self.equipment_repository.get_loadout_by_id(uow, loadout_id)
            if not loadout:
                raise NotFoundException("Loadout not found.", code="LOADOUT_NOT_FOUND")
            if loadout.user_id != user_id:
                raise ForbiddenException("You do not have permission to access this loadout.", code="LOADOUT_ACCESS_DENIED")
            slot_details, equipped_items = self._build_slot_details_for_loadout(uow, user_id, loadout_id)
            cumulative_stats = self.engine.calculate_cumulative_stats(equipped_items, trust_list=True)
        else:
            equipped_items = self.equipment_repository.list_equipped_items(uow, user_id)
            slot_details = self._build_slot_details(equipped_items)
            cumulative_stats = self.engine.calculate_cumulative_stats(equipped_items)

        total_power = cumulative_stats.get("power", 0)

        return EquippedLoadoutResponse(
            hunter_id=user_id,
            equipped_items=slot_details,
            cumulative_stat_bonuses=cumulative_stats,
            total_equipment_power=total_power,
        )

    def list_loadouts(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[LoadoutResponse]:
        """List all named loadouts owned by the user with their equipped items."""
        loadouts = self.equipment_repository.list_user_loadouts(uow, user_id)
        responses: List[LoadoutResponse] = []
        for ld in loadouts:
            slot_details, items = self._build_slot_details_for_loadout(uow, user_id, ld.id)
            stats = self.engine.calculate_cumulative_stats(items, trust_list=True)
            responses.append(
                LoadoutResponse(
                    id=ld.id,
                    user_id=ld.user_id,
                    name=ld.name,
                    is_default=ld.is_default,
                    equipped_items=slot_details,
                    total_equipment_power=stats.get("power", 0),
                    created_at=ld.created_at,
                    updated_at=ld.updated_at,
                )
            )
        return responses

    def get_equipment_stats(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, loadout_id: Optional[uuid.UUID] = None
    ) -> EquipmentStatsResponse:
        """Compute aggregate equipped power, stat bonuses, and durability penalties."""
        equipped_items = self.equipment_repository.list_equipped_items(
            uow, user_id, loadout_id=loadout_id
        )
        cumulative_stats = self.engine.calculate_cumulative_stats(
            equipped_items, trust_list=(loadout_id is not None)
        )
        total_power = cumulative_stats.get("power", 0)

        effective_power = 0
        broken_count = 0
        for item in equipped_items:
            if item.current_durability <= 0:
                broken_count += 1
                multiplier = 0.0
            elif item.max_durability > 0 and item.current_durability < (item.max_durability * 0.2):
                multiplier = 0.5
            else:
                multiplier = 1.0
            effective_power += int(round(item.power_bonus * multiplier))

        return EquipmentStatsResponse(
            hunter_id=user_id,
            equipped_count=len(equipped_items),
            total_equipment_power=total_power,
            effective_equipment_power=effective_power,
            broken_items_count=broken_count,
            cumulative_stat_bonuses=cumulative_stats,
        )

    def list_user_inventory(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_type: Optional[ItemType] = None
    ) -> List[InventoryItemSchema]:
        """List all inventory items owned by a user."""
        items = self.equipment_repository.list_user_inventory(uow, user_id, item_type)
        return [InventoryItemSchema.model_validate(item) for item in items]

    def resolve_effective_combat_bonuses(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Tuple[Dict[str, int], Dict[str, object]]:
        """Authoritative equipment bonus resolution shared by Progression and Combat.

        Loads default Loadout slot assignments (when present) else equipped InventoryItems
        with affixes eagerly loaded, then delegates validation/enchant/durability scaling
        to EquipmentEngine.calculate_effective_combat_bonuses().
        """
        default_loadout = self.equipment_repository.get_user_default_loadout(uow, user_id)
        slot_map: Dict[uuid.UUID, EquipmentSlot] = {}
        loadout_id: Optional[str] = None
        trust_list = False
        equipped_items: List[InventoryItem]

        if default_loadout is not None:
            eq_rows = (
                uow.db.execute(
                    select(Equipment).where(
                        Equipment.user_id == user_id,
                        Equipment.loadout_id == default_loadout.id,
                    )
                )
                .scalars()
                .all()
            )
            item_ids: List[uuid.UUID] = []
            for eq in eq_rows:
                if eq.inventory_item_id is not None:
                    slot_map[eq.inventory_item_id] = eq.slot
                    item_ids.append(eq.inventory_item_id)
            if item_ids:
                equipped_items = list(
                    uow.db.execute(
                        select(InventoryItem)
                        .options(selectinload(InventoryItem.affixes))
                        .where(
                            InventoryItem.id.in_(item_ids),
                            InventoryItem.deleted_at.is_(None),
                        )
                    )
                    .scalars()
                    .all()
                )
                loadout_id = str(default_loadout.id)
                trust_list = True
            else:
                equipped_items = list(
                    uow.db.execute(
                        select(InventoryItem)
                        .options(selectinload(InventoryItem.affixes))
                        .where(
                            InventoryItem.user_id == user_id,
                            InventoryItem.is_equipped.is_(True),
                            InventoryItem.deleted_at.is_(None),
                        )
                    )
                    .scalars()
                    .all()
                )
        else:
            equipped_items = list(
                uow.db.execute(
                    select(InventoryItem)
                    .options(selectinload(InventoryItem.affixes))
                    .where(
                        InventoryItem.user_id == user_id,
                        InventoryItem.is_equipped.is_(True),
                        InventoryItem.deleted_at.is_(None),
                    )
                )
                .scalars()
                .all()
            )

        bonuses, meta = self.engine.calculate_effective_combat_bonuses(
            equipped_items,
            owner_id=user_id,
            slot_by_item_id=slot_map,
            trust_equipped_list=trust_list,
        )
        meta["loadout_id"] = loadout_id
        return bonuses, meta
