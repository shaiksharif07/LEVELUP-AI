"""Equipment & Inventory Service orchestrating loadouts, item usage, and stat bonus aggregation."""

import logging
import uuid
from typing import Dict, List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.equipment_engine import EquipmentEngine
from app.models.equipment import ConsumableEffectType, EquipmentSlot
from app.models.user import HunterAttribute, InventoryItem, ItemType, Profile
from app.policies.equipment_policy import EquipmentPolicy
from app.repositories.equipment_repository import EquipmentRepository
from app.schemas.equipment import ConsumableUsageResultSchema, EquippedItemSlotDetail, EquippedLoadoutResponse, InventoryItemSchema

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

    def equip_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        slot: EquipmentSlot,
    ) -> InventoryItem:
        """Equip an item into a slot, resolving swaps and verifying policy requirements."""
        with uow:
            profile = uow.db.get(Profile, user_id)
            if not profile:
                raise ValueError("Hunter profile not found.")

            item = self.equipment_repository.get_item_by_id(uow, item_id)
            if not item or item.user_id != user_id:
                raise ValueError("Inventory item not found or does not belong to user.")

            # Validate eligibility via EquipmentPolicy
            decision = self.policy.evaluate(context=profile, request=item)
            if not decision.granted:
                raise ValueError(decision.reason or "Hunter is not qualified to equip this item.")

            currently_in_slot = self.equipment_repository.get_equipped_item_in_slot(uow, user_id, slot)

            # Delegate state transition to EquipmentEngine
            result = self.engine.equip_item(
                item=item,
                target_slot=slot,
                currently_equipped_in_slot=currently_in_slot,
            )

            if not result.success or not result.data:
                raise ValueError(result.primary_error or "Failed to equip item.")

            payload = result.data
            if payload.unequipped_item:
                self.equipment_repository.save_inventory_item(uow, payload.unequipped_item)

            saved_item = self.equipment_repository.save_inventory_item(uow, payload.equipped_item)
            uow.collect_events(result.events)

            logger.info(f"Hunter {user_id} equipped item '{item.item_name}' into slot '{slot.value}'.")
            return saved_item

    def unequip_item(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        slot: EquipmentSlot,
    ) -> InventoryItem:
        """Unequip an item from an assigned equipment slot."""
        with uow:
            currently_in_slot = self.equipment_repository.get_equipped_item_in_slot(uow, user_id, slot)
            if not currently_in_slot:
                raise ValueError(f"No item currently equipped in slot '{slot.value}'.")

            result = self.engine.unequip_item(currently_in_slot)
            if not result.success or not result.data:
                raise ValueError(result.primary_error or "Failed to unequip item.")

            saved_item = self.equipment_repository.save_inventory_item(uow, result.data)
            uow.collect_events(result.events)

            logger.info(f"Hunter {user_id} unequipped item from slot '{slot.value}'.")
            return saved_item

    def use_consumable(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        item_id: uuid.UUID,
        quantity: int = 1,
    ) -> ConsumableUsageResultSchema:
        """Process consumable potion or buff item usage."""
        with uow:
            item = self.equipment_repository.get_item_by_id(uow, item_id)
            if not item or item.user_id != user_id:
                raise ValueError("Consumable item not found in inventory.")

            if item.item_type != ItemType.CONSUMABLE:
                raise ValueError(f"Item '{item.item_name}' is not a consumable.")

            if item.quantity < quantity:
                raise ValueError(f"Insufficient quantity of '{item.item_name}'. Available: {item.quantity}.")

            props = item.properties or {}
            effect_type_str = props.get("effect_type", ConsumableEffectType.STAT_BUFF.value)

            try:
                effect_type = ConsumableEffectType(effect_type_str)
            except ValueError:
                effect_type = ConsumableEffectType.STAT_BUFF

            effect_amount = int(props.get("effect_amount", 10)) * quantity

            # Deduct quantity
            item.quantity -= quantity
            if item.quantity <= 0:
                uow.db.delete(item)
            else:
                self.equipment_repository.save_inventory_item(uow, item)

            # Apply effect to Hunter Attribute row if applicable
            profile = uow.db.get(Profile, user_id)
            if profile:
                target_stat_name = props.get("stat_name", "strength")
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
                item_name=item.item_name,
                effect_type=effect_type,
                amount=effect_amount,
                remaining_quantity=max(0, item.quantity),
                message=f"Successfully used {quantity}x '{item.item_name}'. Applied {effect_type.value} (+{effect_amount}).",
            )


class EquipmentQueryService:
    """Service handling read queries for equipment loadouts and user inventory."""

    def __init__(
        self,
        equipment_repository: EquipmentRepository,
        equipment_engine: Optional[EquipmentEngine] = None,
    ) -> None:
        self.equipment_repository = equipment_repository
        self.engine = equipment_engine or EquipmentEngine()

    def get_equipped_loadout(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> EquippedLoadoutResponse:
        """Retrieve all equipment slots and calculate cumulative stat bonuses."""
        equipped_items = self.equipment_repository.list_equipped_items(uow, user_id)
        slot_details: List[EquippedItemSlotDetail] = []

        # Create mapping by slot
        equipped_by_slot: Dict[str, InventoryItem] = {}
        for item in equipped_items:
            props = item.properties or {}
            slot_name = props.get("slot")
            if slot_name:
                equipped_by_slot[slot_name] = item

        for slot_enum in EquipmentSlot:
            item_in_slot = equipped_by_slot.get(slot_enum.value)
            item_schema = InventoryItemSchema.model_validate(item_in_slot) if item_in_slot else None
            slot_details.append(EquippedItemSlotDetail(slot=slot_enum, item=item_schema))

        cumulative_stats = self.engine.calculate_cumulative_stats(equipped_items)
        total_power = cumulative_stats.get("power", 0)

        return EquippedLoadoutResponse(
            hunter_id=user_id,
            equipped_items=slot_details,
            cumulative_stat_bonuses=cumulative_stats,
            total_equipment_power=total_power,
        )

    def list_user_inventory(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, item_type: Optional[ItemType] = None
    ) -> List[InventoryItemSchema]:
        """List all inventory items owned by a user."""
        items = self.equipment_repository.list_user_inventory(uow, user_id, item_type)
        return [InventoryItemSchema.model_validate(item) for item in items]
