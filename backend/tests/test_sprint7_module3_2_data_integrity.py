"""Sprint 7 Module 3.2 tests: migration downgrade safety, data preservation, and repair economy contract."""

import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.core.exceptions import ValidationException
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.economy import GoldLedgerEntry, GoldTransactionType
from app.models.inventory import RepairHistory
from app.models.item import ItemCategory
from app.models.user import InventoryItem, ItemType, Profile, User
from app.services.inventory_command_service import InventoryCommandService


def _alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_migration_0007_downgrade_succeeds_without_null_rows_and_aborts_with_anonymized_rows(
    tmp_path: Path,
):
    db_file = tmp_path / "m0007_safety.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _alembic_cfg(db_url)

    # Upgrade to 0006 -> 0007 cleanly
    command.upgrade(cfg, "0006_add_gold_ledger")
    command.upgrade(cfg, "0007_gold_ledger_retention_fk")

    # With zero NULL rows, downgrade 0007 -> 0006 succeeds cleanly
    command.downgrade(cfg, "0006_add_gold_ledger")

    # Re-upgrade to 0007 and test anonymized row retention
    command.upgrade(cfg, "0007_gold_ledger_retention_fk")

    eng = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _enable_fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    sf = sessionmaker(bind=eng, autocommit=False, autoflush=False)
    with sf() as db:
        u = User(
            username="m32_u",
            email="m32@levelup.ai",
            hashed_password="hash",
            is_active=True,
        )
        db.add(u)
        db.flush()
        entry = GoldLedgerEntry(
            user_id=u.id,
            transaction_type=GoldTransactionType.CREDIT,
            amount=250,
            balance_before=0,
            balance_after=250,
            reason="audit_keep",
            metadata_json={},
            created_at=datetime.now(timezone.utc),
        )
        db.add(entry)
        db.commit()
        user_id = u.id
        entry_id = entry.id

    # Delete user via raw SQL so future migrations (0009+) adding columns to ORM
    # models do not break this 0007-pinned foreign-key retention test.
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id.hex})

    # Downgrade MUST abort with actionable RuntimeError instead of deleting the row
    with pytest.raises(RuntimeError, match="Cannot safely downgrade 0007_gold_ledger_retention_fk"):
        command.downgrade(cfg, "0006_add_gold_ledger")

    # Verify row count, NULL user_id, and exact financial amount are preserved
    with sf() as db:
        retained = db.get(GoldLedgerEntry, entry_id)
        assert retained is not None
        assert retained.user_id is None
        assert retained.amount == 250
        assert retained.reason == "audit_keep"
        assert db.execute(text("SELECT COUNT(*) FROM gold_ledger")).scalar_one() == 1
    eng.dispose()


def test_repair_debits_gold_atomically_via_economy_service_and_rolls_back(
    db_session: Session,
):
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"rep_{suffix}",
        email=f"rep_{suffix}@levelup.ai",
        hashed_password="hashed_password",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(Profile(user_id=user.id, level=5, power_score=100, gold=50))
    item = InventoryItem(
        user_id=user.id,
        item_name="Worn Spear",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=1,
        current_durability=80,
        max_durability=100,
    )
    db_session.add(item)
    db_session.commit()
    item_id = item.id

    svc = InventoryCommandService()

    # Player has only 50 gold, repair costs 100 -> rejected atomically with no changes
    with pytest.raises(ValidationException) as exc_info:
        svc.repair_item(SQLAlchemyUnitOfWork(db_session), user.id, item_id, cost_paid=100)
    assert exc_info.value.code == "INSUFFICIENT_GOLD"
    db_session.expire_all()
    assert db_session.get(InventoryItem, item_id).current_durability == 80  # type: ignore[union-attr]
    assert db_session.get(Profile, user.id).gold == 50  # type: ignore[union-attr]
    assert db_session.execute(select(GoldLedgerEntry)).scalars().all() == []

    # Fund player with 250 gold; simulate RepairHistory failure -> rolls back BOTH gold & durability
    prof = db_session.get(Profile, user.id)
    assert prof is not None
    prof.gold = 250
    db_session.commit()

    with patch(
        "app.repositories.history_repository.HistoryRepository.record_repair",
        side_effect=RuntimeError("history write failed"),
    ):
        with pytest.raises(RuntimeError, match="history write failed"):
            svc.repair_item(SQLAlchemyUnitOfWork(db_session), user.id, item_id, cost_paid=100)

    db_session.expire_all()
    assert db_session.get(InventoryItem, item_id).current_durability == 80  # type: ignore[union-attr]
    assert db_session.get(Profile, user.id).gold == 250  # type: ignore[union-attr]
    assert db_session.execute(select(GoldLedgerEntry)).scalars().all() == []

    # Valid repair with overpaid client value charges ONLY server-calculated required_cost (100)
    repaired_item, repaired_pts = svc.repair_item(
        SQLAlchemyUnitOfWork(db_session), user.id, item_id, cost_paid=999
    )
    assert repaired_pts == 20
    assert repaired_item.current_durability == 100
    db_session.expire_all()
    assert db_session.get(Profile, user.id).gold == 150  # 250 - 100
    ledger_rows = db_session.execute(
        select(GoldLedgerEntry).where(GoldLedgerEntry.user_id == user.id)
    ).scalars().all()
    assert len(ledger_rows) == 1
    assert ledger_rows[0].transaction_type == GoldTransactionType.DEBIT
    assert ledger_rows[0].amount == 100
    assert ledger_rows[0].reason == "item_repair"
    hist_rows = db_session.execute(
        select(RepairHistory).where(RepairHistory.inventory_item_id == item_id)
    ).scalars().all()
    assert len(hist_rows) == 1
    assert hist_rows[0].cost_gold == 100
