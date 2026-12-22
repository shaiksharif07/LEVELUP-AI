"""Architecture consolidation tests for Phase C (DEF-08, DEF-09, DEF-14, formulas)."""

import uuid
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from app.core.shared.uow.unit_of_work import UnitOfWork as SharedUnitOfWork
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.level_engine import LevelEngine
from app.engines.rank_engine import resolve_rank
from app.engines.stat_calculation_engine import StatCalculationEngine
from app.engines.xp_engine import calculate_required_xp
from app.models.equipment import EquipmentSlot
from app.models.hunter import AttributeType
from app.models.item import ItemCategory
from app.models.user import HunterRank, InventoryItem, ItemType, Profile, User
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.hunter_attribute_repository import (
    SQLAlchemyHunterAttributeRepository,
)
from app.services.equipment_service import (
    EquipmentCommandService,
    EquipmentQueryService,
)
from app.services.gamification import calculate_xp_for_level


def _seed_hunter(db: Session) -> User:
    suffix = uuid.uuid4().hex[:8]
    user = User(username=f"arch_{suffix}", email=f"arch_{suffix}@levelup.ai", hashed_password="pw")
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=20, power_score=2000, gold=0))
    db.commit()
    db.refresh(user)
    return user


def test_def08_same_item_across_multiple_named_loadouts(db_session: Session):
    """Equipping one item into a non-default loadout must not corrupt the default loadout slot."""
    user = _seed_hunter(db_session)
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyEquipmentRepository()
    cmd = EquipmentCommandService(equipment_repository=repo)
    qry = EquipmentQueryService(equipment_repository=repo)

    ld_default = cmd.create_loadout(uow, user.id, name="Main", is_default=True)
    ld_alt = cmd.create_loadout(uow, user.id, name="Alt", is_default=False)

    dagger = InventoryItem(
        user_id=user.id,
        item_name="Shared Dagger",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        power_bonus=150,
    )
    db_session.add(dagger)
    db_session.commit()

    # Equip into default WEAPON_MAIN
    cmd.equip_item(uow, user.id, dagger.id, EquipmentSlot.WEAPON_MAIN, loadout_id=ld_default.id)
    # Equip same dagger into non-default WEAPON_OFF
    cmd.equip_item(uow, user.id, dagger.id, EquipmentSlot.WEAPON_OFF, loadout_id=ld_alt.id)

    main_res = qry.get_equipped_loadout(uow, user.id, loadout_id=ld_default.id)
    alt_res = qry.get_equipped_loadout(uow, user.id, loadout_id=ld_alt.id)

    main_slot = next(s for s in main_res.equipped_items if s.slot == EquipmentSlot.WEAPON_MAIN)
    alt_slot = next(s for s in alt_res.equipped_items if s.slot == EquipmentSlot.WEAPON_OFF)

    assert main_slot.item is not None and main_slot.item.id == dagger.id
    assert alt_slot.item is not None and alt_slot.item.id == dagger.id
    assert main_res.total_equipment_power == 150
    assert alt_res.total_equipment_power == 150


def test_def09_consumable_buff_updates_canonical_attribute_records(db_session: Session):
    """Using a stat buff potion must update canonical hunter_attribute_records used by ProgressionService."""
    user = _seed_hunter(db_session)
    uow = SQLAlchemyUnitOfWork(db_session)
    eq_repo = SQLAlchemyEquipmentRepository()
    attr_repo = SQLAlchemyHunterAttributeRepository()
    cmd = EquipmentCommandService(equipment_repository=eq_repo)

    potion = InventoryItem(
        user_id=user.id,
        item_name="Elixir of Might",
        item_type=ItemType.CONSUMABLE,
        category=ItemCategory.CONSUMABLE,
        quantity=1,
        properties={"effect_type": "stat_buff", "stat_name": "strength", "effect_amount": 15},
    )
    db_session.add(potion)
    db_session.commit()

    cmd.use_consumable(uow, user.id, potion.id, quantity=1)

    str_rec = attr_repo.get_attribute(uow, user.id, AttributeType.STRENGTH)
    assert str_rec is not None
    assert str_rec.buff_bonus == 15
    assert str_rec.final_value == 25  # 10 base + 15 buff

    # Equipment requiring strength=25 must now succeed using canonical records
    heavy_axe = InventoryItem(
        user_id=user.id,
        item_name="Titan Axe",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        power_bonus=200,
        properties={"required_attributes": {"strength": 25}},
    )
    db_session.add(heavy_axe)
    db_session.commit()

    equipped = cmd.equip_item(uow, user.id, heavy_axe.id, EquipmentSlot.WEAPON_MAIN)
    assert equipped.is_equipped is True


def test_def14_unified_uow_and_post_commit_error_recording():
    """Shared UnitOfWork must alias SQLAlchemyUnitOfWork and record post-commit event failures honestly."""
    assert SharedUnitOfWork is SQLAlchemyUnitOfWork

    mock_db = MagicMock()
    uow = SQLAlchemyUnitOfWork(db=mock_db)
    uow.collect_event(MagicMock())

    with patch("app.core.unit_of_work.event_bus.publish", side_effect=RuntimeError("subscriber boom")):
        uow.commit()

    mock_db.commit.assert_called_once()
    mock_db.rollback.assert_not_called()
    assert len(uow.last_event_errors) == 1
    assert "subscriber boom" in str(uow.last_event_errors[0])


@pytest.mark.parametrize("level", [1, 5, 10, 25, 50])
def test_formula_regression_xp_and_rank_consistency(level: int):
    """Ensure XP scaling formulas match across modules and rank thresholds remain stable."""
    expected = int(100 * (level ** 1.5))
    assert LevelEngine.get_xp_for_level(level) == expected
    assert calculate_required_xp(level) == expected
    assert calculate_xp_for_level(level) == expected

    assert resolve_rank(0) == HunterRank.E
    assert resolve_rank(1000) == HunterRank.D
    assert resolve_rank(1500) == HunterRank.C
    assert resolve_rank(4000) == HunterRank.S
    assert resolve_rank(10000) == HunterRank.MONARCH

    stats = StatCalculationEngine().calculate_stats(attributes={AttributeType.STRENGTH: 20})
    assert stats.success is True and stats.data is not None
    assert stats.data.power_score > 0
