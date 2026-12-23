"""Database foundation regression tests for Phase B (DEF-04, DEF-05, DEF-07, DEF-11)."""

import uuid
from datetime import date
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from alembic import command
from app.core.database import Base, create_db_engine, normalize_database_url
from app.core.exceptions import ConflictException
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.equipment import (
    Equipment,
    EquipmentSlot,
    ItemTemplate,
    Loadout,
    LootClaim,
    LootDropRule,
    LootTable,
    Rarity,
)
from app.models.hunter import AttributeType, HunterAttributeModel
from app.models.item import ItemCategory
from app.models.skill import HunterSkill, Skill, SkillCategory, SkillType
from app.models.user import (
    AuditLog,
    DailyProgress,
    HunterRank,
    InventoryItem,
    ItemType,
    Profile,
    User,
)
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.loot_repository import SQLAlchemyLootRepository
from app.services.loot_service import LootService


def _seed_user(db: Session) -> User:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"db_{suffix}",
        email=f"db_{suffix}@levelup.ai",
        hashed_password="pw",
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=5, power_score=1500, gold=100))
    db.commit()
    db.refresh(user)
    return user


def test_def04_alembic_upgrade_downgrade_cycle(tmp_path: Path):
    """Verify Alembic migrations upgrade cleanly to 45 tables and downgrade cleanly."""
    db_file = tmp_path / "alembic_cycle.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # Upgrade head
    command.upgrade(cfg, "head")
    eng = create_db_engine(db_url)
    tables_after_up = set(inspect(eng).get_table_names()) - {"alembic_version"}
    expected_tables = set(Base.metadata.tables.keys())
    assert expected_tables == tables_after_up
    assert len(tables_after_up) == 61
    assert "loot_claims" in tables_after_up
    assert "outbox_events" in tables_after_up
    assert "trades" in tables_after_up
    assert "gold_ledger" in tables_after_up
    assert "friendships" in tables_after_up
    assert "guilds" in tables_after_up
    assert "activity_events" in tables_after_up
    assert "quest_claims" in tables_after_up
    assert "combat_encounters" in tables_after_up
    assert "enemy_definitions" in tables_after_up

    # Downgrade base
    command.downgrade(cfg, "base")
    tables_after_down = set(inspect(eng).get_table_names()) - {"alembic_version"}
    assert tables_after_down == set()

    # Upgrade head again (reproducibility)
    command.upgrade(cfg, "head")
    tables_reup = set(inspect(eng).get_table_names()) - {"alembic_version"}
    assert tables_reup == expected_tables
    eng.dispose()


def test_def05_loot_claim_table_enforces_uniqueness_independent_of_audit_logs(db_session: Session):
    """Loot idempotency must hold even when audit_logs rows are purged."""
    user = _seed_user(db_session)
    template = ItemTemplate(
        name=f"Fang_{uuid.uuid4().hex[:6]}",
        description="Test dagger",
        category=ItemCategory.WEAPON,
        item_type=ItemType.WEAPON,
        rarity=Rarity.RARE,
        slot=EquipmentSlot.WEAPON_MAIN,
        rank_requirement=HunterRank.E,
        level_requirement=1,
    )
    table = LootTable(name=f"Tbl_{uuid.uuid4().hex[:6]}", rank_requirement=HunterRank.E)
    db_session.add_all([template, table])
    db_session.flush()
    db_session.add(
        LootDropRule(
            loot_table_id=table.id,
            item_template_id=template.id,
            drop_chance=1.0,
            min_quantity=1,
            max_quantity=1,
        )
    )
    db_session.commit()

    uow = SQLAlchemyUnitOfWork(db_session)
    svc = LootService(
        loot_repository=SQLAlchemyLootRepository(),
        equipment_repository=SQLAlchemyEquipmentRepository(),
    )

    resp = svc.claim_loot(uow, user.id, table.id, idempotency_key="unique-claim-001")
    assert len(resp.claimed_items) == 1

    # Purge audit_logs entirely — idempotency MUST still block duplicate claims!
    db_session.query(AuditLog).delete()
    db_session.commit()

    with pytest.raises(ConflictException) as exc:
        svc.claim_loot(uow, user.id, table.id, idempotency_key="unique-claim-001")
    assert exc.value.code == "LOOT_ALREADY_CLAIMED"

    # Direct DB duplicate insert into loot_claims raises IntegrityError
    dup = LootClaim(
        user_id=user.id,
        loot_table_id=table.id,
        idempotency_key="unique-claim-001",
        source="direct",
    )
    db_session.add(dup)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_def07_database_check_and_unique_constraints(db_session: Session):
    """Verify check and composite unique constraints reject invalid state at the DB layer."""
    user = _seed_user(db_session)

    # 1. Negative item quantity rejected
    bad_qty = InventoryItem(
        user_id=user.id,
        item_name="Bad Qty",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=-1,
    )
    db_session.add(bad_qty)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # 2. Durability > max_durability rejected
    bad_dur = InventoryItem(
        user_id=user.id,
        item_name="Bad Dur",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        current_durability=150,
        max_durability=100,
    )
    db_session.add(bad_dur)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # 3. Duplicate equipment slot in same loadout rejected
    loadout = Loadout(user_id=user.id, name="Build A", is_default=True)
    db_session.add(loadout)
    db_session.flush()
    eq1 = Equipment(user_id=user.id, loadout_id=loadout.id, slot=EquipmentSlot.WEAPON_MAIN)
    eq2 = Equipment(user_id=user.id, loadout_id=loadout.id, slot=EquipmentSlot.WEAPON_MAIN)
    db_session.add(eq1)
    db_session.flush()
    db_session.add(eq2)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # 4. Duplicate attribute record rejected
    a1 = HunterAttributeModel(user_id=user.id, attribute_type=AttributeType.STRENGTH)
    a2 = HunterAttributeModel(user_id=user.id, attribute_type=AttributeType.STRENGTH)
    db_session.add(a1)
    db_session.flush()
    db_session.add(a2)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # 5. Duplicate skill rejected
    sk = Skill(
        name=f"Slash_{uuid.uuid4().hex[:6]}",
        description="Slash",
        skill_type=SkillType.ACTIVE,
        category=SkillCategory.COMBAT,
    )
    db_session.add(sk)
    db_session.flush()
    db_session.add(HunterSkill(user_id=user.id, skill_id=sk.id))
    db_session.flush()
    db_session.add(HunterSkill(user_id=user.id, skill_id=sk.id))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    # 6. Duplicate daily_progress rejected
    today = date.today()
    db_session.add(DailyProgress(user_id=user.id, date=today))
    db_session.flush()
    db_session.add(DailyProgress(user_id=user.id, date=today))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_def11_sqlite_file_engine_creation(tmp_path: Path):
    """create_db_engine must support SQLite file URLs without pool_size/max_overflow errors."""
    db_file = tmp_path / "file_engine.db"
    eng = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    with eng.connect() as conn:
        assert conn.exec_driver_sql("SELECT 1").scalar() == 1
    eng.dispose()
    # Confirm PostgreSQL driver normalization always selects psycopg2
    assert normalize_database_url("postgresql://u:p@h:5432/db") == "postgresql+psycopg2://u:p@h:5432/db"
    assert normalize_database_url("postgres://u:p@h:5432/db") == "postgresql+psycopg2://u:p@h:5432/db"
    assert normalize_database_url("postgresql+psycopg2://u:p@h:5432/db") == "postgresql+psycopg2://u:p@h:5432/db"
    assert normalize_database_url("sqlite:///./local.db") == "sqlite:///./local.db"
    # Clean sanity check that standard create_engine import pattern still works
    assert create_engine is not None
