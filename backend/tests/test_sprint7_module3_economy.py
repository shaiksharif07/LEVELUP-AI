"""Focused tests for Sprint 7 Module 3: Economy Hardening & Immutable Gold Ledger."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, create_db_engine
from app.core.exceptions import ConflictException, ValidationException
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.economy import GoldLedgerEntry
from app.models.item import ItemCategory
from app.models.outbox import OutboxEvent
from app.models.user import InventoryItem, ItemType, Profile, User, UserRole
from app.services.economy_service import EconomyService
from app.services.trade_service import TradeService


def _make_hunter(
    db: Session, gold: int = 100, role: UserRole = UserRole.PLAYER
) -> tuple[User, dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"ec_{suffix}",
        email=f"ec_{suffix}@levelup.ai",
        hashed_password="hashed_password",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=10, power_score=100, gold=gold))
    db.commit()
    db.refresh(user)
    token = create_access_token(str(user.id), user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


def test_credit_debit_validation_and_idempotency(db_session: Session):
    user, _ = _make_hunter(db_session, gold=100)
    svc = EconomyService()

    # Invalid amounts rejected
    with pytest.raises(ValidationException):
        svc.credit_gold(SQLAlchemyUnitOfWork(db_session), user.id, 0, "bad")
    with pytest.raises(ValidationException):
        svc.debit_gold(SQLAlchemyUnitOfWork(db_session), user.id, -5, "bad")
    with pytest.raises(ValidationException):
        svc.credit_gold(
            SQLAlchemyUnitOfWork(db_session), user.id, 2_000_000_000, "too_big"
        )

    # Credit + idempotent replay returns same entry without double-crediting
    c1 = svc.credit_gold(
        SQLAlchemyUnitOfWork(db_session),
        user.id,
        50,
        "quest_reward",
        idempotency_key="cred-1",
    )
    c2 = svc.credit_gold(
        SQLAlchemyUnitOfWork(db_session),
        user.id,
        50,
        "quest_reward",
        idempotency_key="cred-1",
    )
    assert c1.id == c2.id
    assert c1.balance_before == 100
    assert c1.balance_after == 150

    # Conflicting reuse of same idempotency key rejected
    with pytest.raises(ConflictException) as exc_info:
        svc.credit_gold(
            SQLAlchemyUnitOfWork(db_session),
            user.id,
            99,
            "quest_reward",
            idempotency_key="cred-1",
        )
    assert exc_info.value.code == "IDEMPOTENCY_KEY_CONFLICT"

    # Successful debit
    d1 = svc.debit_gold(
        SQLAlchemyUnitOfWork(db_session),
        user.id,
        40,
        "shop_purchase",
        idempotency_key="deb-1",
    )
    assert d1.balance_before == 150
    assert d1.balance_after == 110

    # Insufficient balance rejected with zero ledger change
    with pytest.raises(ValidationException) as exc_ins:
        svc.debit_gold(SQLAlchemyUnitOfWork(db_session), user.id, 999, "too_expensive")
    assert exc_ins.value.code == "INSUFFICIENT_GOLD"
    assert svc.get_balance(SQLAlchemyUnitOfWork(db_session), user.id) == 110


def test_atomic_rollback_when_ledger_insert_fails(db_session: Session):
    user, _ = _make_hunter(db_session, gold=100)
    svc = EconomyService()

    with patch.object(
        svc.repository, "append_entry", side_effect=RuntimeError("ledger boom")
    ):
        with pytest.raises(RuntimeError, match="ledger boom"):
            svc.credit_gold(SQLAlchemyUnitOfWork(db_session), user.id, 75, "boom")

    db_session.expire_all()
    assert svc.get_balance(SQLAlchemyUnitOfWork(db_session), user.id) == 100
    rows = db_session.execute(
        select(GoldLedgerEntry).where(GoldLedgerEntry.user_id == user.id)
    ).scalars().all()
    assert rows == []


def test_trade_integration_writes_ledger_and_rolls_back_atomically(db_session: Session):
    alice, _ = _make_hunter(db_session, gold=200)
    bob, _ = _make_hunter(db_session, gold=300)
    sword = InventoryItem(
        user_id=alice.id,
        item_name="Economy Blade",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=1,
        tradeable=True,
    )
    db_session.add(sword)
    db_session.commit()

    trade_svc = TradeService()
    trade = trade_svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[sword.id],
        counterparty_item_ids=[],
        initiator_gold=25,
        counterparty_gold=100,
    )

    # Mid-trade failure rolls back BOTH gold ledger entries AND item swap
    with patch.object(
        trade_svc.repository,
        "record_trade_history",
        side_effect=RuntimeError("history boom"),
    ):
        with pytest.raises(RuntimeError, match="history boom"):
            trade_svc.accept_trade(
                SQLAlchemyUnitOfWork(db_session), trade.id, bob.id
            )

    db_session.expire_all()
    assert db_session.execute(select(Profile).where(Profile.user_id == alice.id)).scalar_one().gold == 200
    assert db_session.execute(select(Profile).where(Profile.user_id == bob.id)).scalar_one().gold == 300
    assert db_session.execute(select(GoldLedgerEntry)).scalars().all() == []

    # Successful accept writes exact bilateral ledger entries (4 rows: 2x TRANSFER_OUT + 2x TRANSFER_IN)
    trade_svc.accept_trade(SQLAlchemyUnitOfWork(db_session), trade.id, bob.id)
    db_session.expire_all()
    alice_prof = db_session.execute(select(Profile).where(Profile.user_id == alice.id)).scalar_one()
    bob_prof = db_session.execute(select(Profile).where(Profile.user_id == bob.id)).scalar_one()
    assert alice_prof.gold == 275  # 200 - 25 + 100
    assert bob_prof.gold == 225  # 300 - 100 + 25
    entries = db_session.execute(select(GoldLedgerEntry)).scalars().all()
    assert len(entries) == 4


def test_outbox_persists_economy_events_atomically(db_session: Session):
    alice, _ = _make_hunter(db_session, gold=100)
    bob, _ = _make_hunter(db_session, gold=100)
    svc = EconomyService()

    svc.credit_gold(SQLAlchemyUnitOfWork(db_session, use_outbox=True), alice.id, 30, "bonus")
    svc.debit_gold(SQLAlchemyUnitOfWork(db_session, use_outbox=True), alice.id, 10, "fee")
    svc.transfer_gold(
        SQLAlchemyUnitOfWork(db_session, use_outbox=True), alice.id, bob.id, 20, "gift"
    )

    outbox_types = sorted(
        row.event_type
        for row in db_session.execute(select(OutboxEvent)).scalars().all()
    )
    assert "gold_credited" in outbox_types
    assert "gold_debited" in outbox_types
    assert "gold_transferred" in outbox_types


def test_economy_api_rbac_isolation_and_pagination(
    client: TestClient, db_session: Session
):
    alice, alice_h = _make_hunter(db_session, gold=100)
    bob, bob_h = _make_hunter(db_session, gold=50)
    _admin, admin_h = _make_hunter(db_session, gold=0, role=UserRole.ADMIN)

    # Unauthenticated rejected
    assert client.get("/api/v1/economy/balance").status_code == 401
    assert client.get("/api/v1/economy/transactions").status_code == 401

    # Ordinary player cannot call admin adjust
    assert (
        client.post(
            "/api/v1/economy/admin/adjust",
            json={
                "target_user_id": str(alice.id),
                "amount": 500,
                "direction": "credit",
                "reason": "hack",
            },
            headers=alice_h,
        ).status_code
        == 403
    )

    # Admin credits Alice idempotently
    adj1 = client.post(
        "/api/v1/economy/admin/adjust",
        json={
            "target_user_id": str(alice.id),
            "amount": 250,
            "direction": "credit",
            "reason": "support_comp",
            "idempotency_key": "adj-1",
        },
        headers=admin_h,
    )
    assert adj1.status_code == 200
    assert adj1.json()["data"]["balance_after"] == 350

    adj2 = client.post(
        "/api/v1/economy/admin/adjust",
        json={
            "target_user_id": str(alice.id),
            "amount": 250,
            "direction": "credit",
            "reason": "support_comp",
            "idempotency_key": "adj-1",
        },
        headers=admin_h,
    )
    assert adj2.status_code == 200
    assert adj2.json()["data"]["id"] == adj1.json()["data"]["id"]

    # Alice sees own balance & ledger; Bob sees zero of Alice's entries
    assert client.get("/api/v1/economy/balance", headers=alice_h).json()["data"]["gold"] == 350
    assert client.get("/api/v1/economy/balance", headers=bob_h).json()["data"]["gold"] == 50
    assert client.get("/api/v1/economy/transactions", headers=alice_h).json()["data"]["pagination"]["total"] == 1
    assert client.get("/api/v1/economy/transactions", headers=bob_h).json()["data"]["pagination"]["total"] == 0
    assert client.get("/api/v1/economy/transactions?page_size=101", headers=alice_h).status_code == 422


def test_concurrent_credits_debits_and_transfers_sqlite_file(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'economy_race.db').as_posix()}"
    eng = create_db_engine(db_url)
    Base.metadata.create_all(eng)
    sf = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    with sf() as db:
        alice, _ = _make_hunter(db, gold=100)
        bob, _ = _make_hunter(db, gold=100)
        alice_id, bob_id = alice.id, bob.id

    barrier = threading.Barrier(4)

    def _debit(_idx: int) -> str:
        barrier.wait()
        with sf() as s:
            try:
                EconomyService().debit_gold(
                    SQLAlchemyUnitOfWork(s), alice_id, 40, "race_debit"
                )
                return "ok"
            except Exception:
                return "blocked"

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_debit, range(4)))

    # On SQLite file DB, atomic conditional UPDATE guarantees balance never goes negative
    assert outcomes.count("ok") <= 2
    with sf() as db:
        bal = EconomyService().get_balance(SQLAlchemyUnitOfWork(db), alice_id)
        assert bal == 100 - (40 * outcomes.count("ok"))
        assert bal >= 0

        # Sequential transfer sanity + reconciliation with bob
        EconomyService().transfer_gold(
            SQLAlchemyUnitOfWork(db), bob_id, alice_id, 25, "settle"
        )
        assert EconomyService().get_balance(SQLAlchemyUnitOfWork(db), bob_id) == 75
    eng.dispose()
