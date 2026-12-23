"""Sprint 7 Module 3.3 tests: historical retention, safe account deletion, and repair idempotency."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.core.database import Base
from app.core.exceptions import ConflictException
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.economy import GoldLedgerEntry
from app.models.inventory import RepairHistory, TradeHistory
from app.models.item import ItemCategory
from app.models.outbox import OutboxEvent
from app.models.trade import Trade
from app.models.user import (
    InventoryItem,
    ItemType,
    Profile,
    RefreshToken,
    User,
)
from app.models.user import (
    Session as UserSession,
)
from app.services.account_deletion_service import AccountDeletionService
from app.services.economy_service import EconomyService
from app.services.inventory_command_service import InventoryCommandService
from app.services.trade_service import TradeService


def _sqlite_fk_session_factory(db_path: Path):
    db_url = f"sqlite:///{db_path.as_posix()}"
    eng = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _enable_fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return db_url, eng, sessionmaker(bind=eng, autocommit=False, autoflush=False)


def _alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _make_user(db: Session, tag: str, gold: int = 200) -> User:
    u = User(
        username=f"m33_{tag}",
        email=f"m33_{tag}@levelup.ai",
        hashed_password="hash",
        is_active=True,
    )
    db.add(u)
    db.flush()
    db.add(Profile(user_id=u.id, level=5, power_score=100, gold=gold))
    db.commit()
    db.refresh(u)
    return u


def test_account_deletion_preserves_all_history_cancels_active_trades_and_revokes_auth(
    tmp_path: Path,
):
    _, eng, sf = _sqlite_fk_session_factory(tmp_path / "acct_del.db")
    Base.metadata.create_all(eng)
    now = datetime.now(timezone.utc)

    with sf() as db:
        alice = _make_user(db, "alice", gold=300)
        bob = _make_user(db, "bob", gold=300)
        alice_id, bob_id = alice.id, bob.id

        # Create session + refresh token for Alice
        sess = UserSession(
            user_id=alice_id,
            device_name="Desktop",
            browser="Chrome",
            os="Linux",
            ip_address="127.0.0.1",
            expires_at=now + timedelta(days=7),
            is_revoked=False,
        )
        db.add(sess)
        db.flush()
        db.add(
            RefreshToken(
                session_id=sess.id,
                token_hash="tok-hash-alice",
                expires_at=now + timedelta(days=7),
            )
        )

        # Create item + repair history + completed trade history + gold ledger
        item_r = InventoryItem(
            user_id=alice_id,
            item_name="Repaired Mace",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            current_durability=80,
            max_durability=100,
        )
        item_t = InventoryItem(
            user_id=alice_id,
            item_name="Traded Gem",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            tradeable=True,
        )
        db.add_all([item_r, item_t])
        db.commit()
        item_r_id, item_t_id = item_r.id, item_t.id

        InventoryCommandService().repair_item(
            SQLAlchemyUnitOfWork(db), alice_id, item_r_id, cost_paid=100
        )
        completed_trade = TradeService().create_trade(
            SQLAlchemyUnitOfWork(db),
            alice_id,
            bob_id,
            [item_t_id],
            [],
            initiator_gold=20,
            counterparty_gold=50,
        )
        TradeService().accept_trade(SQLAlchemyUnitOfWork(db), completed_trade.id, bob_id)

        pending_trade = TradeService().create_trade(
            SQLAlchemyUnitOfWork(db),
            alice_id,
            bob_id,
            [],
            [],
            initiator_gold=10,
        )
        pending_id = pending_trade.id

        # Snapshot counts before deletion
        ledger_count_before = len(db.execute(select(GoldLedgerEntry)).scalars().all())
        repair_count_before = len(db.execute(select(RepairHistory)).scalars().all())
        trade_hist_before = len(db.execute(select(TradeHistory)).scalars().all())
        assert ledger_count_before == 5  # 1 repair + 4 trade transfers
        assert repair_count_before == 1
        assert trade_hist_before == 1

    # Strict mode blocks deletion while active PENDING trade exists
    with sf() as db:
        with pytest.raises(ConflictException) as exc_info:
            AccountDeletionService().delete_account(
                SQLAlchemyUnitOfWork(db), alice_id, cancel_active_trades=False
            )
        assert exc_info.value.code == "ACTIVE_TRADES_EXIST"

    # Safe deletion cancels active trade, revokes auth, emits outbox event, retains all history
    with sf() as db:
        result = AccountDeletionService().delete_account(
            SQLAlchemyUnitOfWork(db, use_outbox=True),
            alice_id,
            cancel_active_trades=True,
        )
        assert result.cancelled_trades == 1
        assert result.revoked_sessions == 1
        assert result.revoked_tokens == 1

    with sf() as db:
        assert db.get(User, alice_id) is None
        assert db.get(User, bob_id) is not None

        # Active trade was cancelled before Alice was removed (and cascaded from trades table)
        assert db.get(Trade, pending_id) is None

        # ALL historical records survive with anonymized NULL refs for deleted Alice
        ledgers = db.execute(select(GoldLedgerEntry)).scalars().all()
        assert len(ledgers) == ledger_count_before
        assert any(e.user_id is None for e in ledgers)
        assert any(e.user_id == bob_id for e in ledgers)

        repairs = db.execute(select(RepairHistory)).scalars().all()
        assert len(repairs) == 1
        assert repairs[0].user_id is None
        assert repairs[0].inventory_item_id is None
        assert repairs[0].cost_gold == 100

        thist = db.execute(select(TradeHistory)).scalars().all()
        assert len(thist) == 1
        assert thist[0].sender_id is None
        assert thist[0].receiver_id == bob_id
        assert thist[0].inventory_item_id == item_t_id

        # Outbox captured ACCOUNT_DELETED and TRADE_CANCELLED events
        ev_types = {e.event_type for e in db.execute(select(OutboxEvent)).scalars().all()}
        assert "account_deleted" in ev_types
        assert "trade_cancelled" in ev_types
    eng.dispose()


def test_account_deletion_rollback_preserves_user_and_sessions_on_failure(tmp_path: Path):
    _, eng, sf = _sqlite_fk_session_factory(tmp_path / "acct_rb.db")
    Base.metadata.create_all(eng)

    with sf() as db:
        alice = _make_user(db, "rb", gold=100)
        alice_id = alice.id
        db.add(
            UserSession(
                user_id=alice_id,
                device_name="Mobile",
                browser="Safari",
                os="iOS",
                ip_address="127.0.0.1",
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
                is_revoked=False,
            )
        )
        db.commit()

    with sf() as db:
        with patch.object(db, "delete", side_effect=RuntimeError("delete exploded")):
            with pytest.raises(RuntimeError, match="delete exploded"):
                AccountDeletionService().delete_account(SQLAlchemyUnitOfWork(db), alice_id)

    with sf() as db:
        assert db.get(User, alice_id) is not None
        sess = db.execute(select(UserSession).where(UserSession.user_id == alice_id)).scalar_one()
        assert sess.is_revoked is False
    eng.dispose()


def test_repair_idempotency_replay_and_conflict(client: TestClient, db_session: Session):
    alice = _make_user(db_session, "rep_idem", gold=500)
    headers = {"Authorization": f"Bearer {create_access_token(str(alice.id), alice.role.value)}"}

    item_a = InventoryItem(
        user_id=alice.id,
        item_name="Shield A",
        item_type=ItemType.ARMOR,
        category=ItemCategory.ARMOR,
        current_durability=80,
        max_durability=100,
    )
    item_b = InventoryItem(
        user_id=alice.id,
        item_name="Shield B",
        item_type=ItemType.ARMOR,
        category=ItemCategory.ARMOR,
        current_durability=80,
        max_durability=100,
    )
    db_session.add_all([item_a, item_b])
    db_session.commit()

    # First repair debits 100 gold and writes 1 ledger + 1 history entry
    r1 = client.post(
        f"/api/v1/inventory/items/{item_a.id}/repair",
        json={"cost_paid": 100, "idempotency_key": "rep-key-1"},
        headers=headers,
    )
    assert r1.status_code == 200
    assert r1.json()["data"]["repaired_points"] == 20

    # Valid retry with same idempotency key succeeds with ZERO second charge
    r2 = client.post(
        f"/api/v1/inventory/items/{item_a.id}/repair",
        json={"cost_paid": 100, "idempotency_key": "rep-key-1"},
        headers=headers,
    )
    assert r2.status_code == 200
    assert r2.json()["data"]["repaired_points"] == 0

    # Conflicting reuse on a different item -> 409 Conflict
    r_conflict = client.post(
        f"/api/v1/inventory/items/{item_b.id}/repair",
        json={"cost_paid": 100, "idempotency_key": "rep-key-1"},
        headers=headers,
    )
    assert r_conflict.status_code == 409

    db_session.expire_all()
    assert EconomyService().get_balance(SQLAlchemyUnitOfWork(db_session), alice.id) == 400
    assert len(db_session.execute(select(RepairHistory)).scalars().all()) == 1
    assert len(db_session.execute(select(GoldLedgerEntry)).scalars().all()) == 1


def test_migration_0008_upgrade_and_safe_downgrade_guard(tmp_path: Path):
    db_path = tmp_path / "m0008.db"
    db_url, eng, sf = _sqlite_fk_session_factory(db_path)
    cfg = _alembic_cfg(db_url)

    command.upgrade(cfg, "0007_gold_ledger_retention_fk")
    command.upgrade(cfg, "0008_historical_retention_fks")

    # Clean downgrade succeeds when no NULL historical refs exist
    command.downgrade(cfg, "0007_gold_ledger_retention_fk")
    command.upgrade(cfg, "0008_historical_retention_fks")

    # Test historical 0008 schema deletion via raw SQL so future migrations (0009+) adding
    # columns/tables to Profile/Guild ORM models don't break this 0008-pinned regression test.
    from sqlalchemy import text

    with sf() as db:
        u = User(
            username="m0008",
            email="m0008@levelup.ai",
            hashed_password="h",
            is_active=True,
        )
        db.add(u)
        db.flush()
        item = InventoryItem(
            user_id=u.id,
            item_name="Mig Axe",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            current_durability=80,
            max_durability=100,
        )
        db.add(item)
        db.flush()
        db.add(
            RepairHistory(
                user_id=u.id,
                inventory_item_id=item.id,
                repaired_durability=20,
                cost_gold=100,
            )
        )
        db.commit()
        u_id_hex = u.id.hex

    with eng.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": u_id_hex})

    # Downgrade MUST abort safely without deleting anonymized repair_history
    with pytest.raises(RuntimeError, match="Cannot safely downgrade 0008_historical_retention_fks"):
        command.downgrade(cfg, "0007_gold_ledger_retention_fk")

    with sf() as db:
        rows = db.execute(select(RepairHistory)).scalars().all()
        assert len(rows) == 1
        assert rows[0].user_id is None
        assert rows[0].inventory_item_id is None
        assert rows[0].cost_gold == 100
    eng.dispose()


def test_deleted_user_tokens_and_sessions_are_rejected(client: TestClient, db_session: Session):
    """Deleted users cannot access protected routes or refresh revoked sessions."""
    from app.core.security import generate_secure_token, hash_token

    alice = _make_user(db_session, "auth_del", gold=100)
    access_token = create_access_token(str(alice.id), alice.role.value)
    raw_refresh = generate_secure_token()
    now = datetime.now(timezone.utc)
    sess = UserSession(
        user_id=alice.id,
        device_name="Desktop",
        browser="Firefox",
        os="Linux",
        ip_address="127.0.0.1",
        expires_at=now + timedelta(days=7),
        is_revoked=False,
    )
    db_session.add(sess)
    db_session.flush()
    db_session.add(
        RefreshToken(
            session_id=sess.id,
            token_hash=hash_token(raw_refresh),
            expires_at=now + timedelta(days=7),
        )
    )
    db_session.commit()

    # Valid before deletion
    assert client.get(
        "/api/v1/economy/balance",
        headers={"Authorization": f"Bearer {access_token}"},
    ).status_code == 200

    AccountDeletionService().delete_account(SQLAlchemyUnitOfWork(db_session), alice.id)

    # Access token rejected after deletion (401)
    assert client.get(
        "/api/v1/economy/balance",
        headers={"Authorization": f"Bearer {access_token}"},
    ).status_code == 401

    # Refresh token rejected after deletion (401)
    assert client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": raw_refresh},
    ).status_code == 401


def test_concurrent_repair_idempotency_never_double_charges(tmp_path: Path):
    """Concurrent repair requests with the same idempotency key charge exactly once."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    _, eng, sf = _sqlite_fk_session_factory(tmp_path / "rep_race.db")
    Base.metadata.create_all(eng)

    with sf() as db:
        alice = _make_user(db, "rep_race", gold=500)
        item = InventoryItem(
            user_id=alice.id,
            item_name="Race Helm",
            item_type=ItemType.ARMOR,
            category=ItemCategory.ARMOR,
            current_durability=80,
            max_durability=100,
        )
        db.add(item)
        db.commit()
        alice_id, item_id = alice.id, item.id

    barrier = threading.Barrier(4)

    def _attempt(_idx: int) -> int:
        barrier.wait()
        with sf() as s:
            _item, pts = InventoryCommandService().repair_item(
                SQLAlchemyUnitOfWork(s),
                alice_id,
                item_id,
                cost_paid=100,
                idempotency_key="concurrent-rep-1",
            )
            return pts

    with ThreadPoolExecutor(max_workers=4) as pool:
        repaired_list = list(pool.map(_attempt, range(4)))

    assert repaired_list.count(20) == 1
    assert repaired_list.count(0) == 3

    with sf() as db:
        assert EconomyService().get_balance(SQLAlchemyUnitOfWork(db), alice_id) == 400
        assert len(db.execute(select(RepairHistory)).scalars().all()) == 1
        assert len(db.execute(select(GoldLedgerEntry)).scalars().all()) == 1
    eng.dispose()
