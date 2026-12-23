"""Focused tests for Sprint 7 Module 1: Atomic Player-to-Player Trading Engine."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import ConflictException
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.inventory import InventoryContainer, TradeHistory
from app.models.item import (
    BoundStatus,
    ContainerType,
    ContainerVisibility,
    ItemCategory,
)
from app.models.trade import Trade, TradeStatus
from app.models.user import InventoryItem, ItemType, Profile, User
from app.services.trade_service import TradeService


def _make_hunter(db: Session, gold: int = 500) -> tuple[User, dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"tr_{suffix}",
        email=f"tr_{suffix}@levelup.ai",
        hashed_password="hashed_password",
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=10, power_score=100, gold=gold))
    db.commit()
    db.refresh(user)
    token = create_access_token(str(user.id), user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


def _make_item(
    db: Session,
    owner_id: uuid.UUID,
    name: str = "Tradeable Blade",
    *,
    tradeable: bool = True,
    is_locked: bool = False,
    is_equipped: bool = False,
    bound_status: BoundStatus = BoundStatus.UNBOUND,
    category: ItemCategory = ItemCategory.WEAPON,
    container_id: uuid.UUID | None = None,
    weight: float = 2.5,
) -> InventoryItem:
    item = InventoryItem(
        user_id=owner_id,
        container_id=container_id,
        item_name=name,
        item_type=ItemType.WEAPON,
        category=category,
        quantity=1,
        weight=weight,
        tradeable=tradeable,
        is_locked=is_locked,
        is_equipped=is_equipped,
        bound_status=bound_status,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def test_successful_atomic_trade_exchange_and_history(
    client: TestClient, db_session: Session
):
    alice, alice_h = _make_hunter(db_session, gold=300)
    bob, bob_h = _make_hunter(db_session, gold=400)

    vault = InventoryContainer(
        owner_id=alice.id,
        name="Alice Vault",
        container_type=ContainerType.VAULT,
        visibility=ContainerVisibility.PRIVATE,
        current_weight=5.0,
    )
    db_session.add(vault)
    db_session.commit()
    db_session.refresh(vault)

    alice_item = _make_item(
        db_session, alice.id, "Alice Sword", container_id=vault.id, weight=5.0
    )
    bob_item = _make_item(db_session, bob.id, "Bob Shield")

    create_resp = client.post(
        "/api/v1/trades",
        json={
            "counterparty_id": str(bob.id),
            "initiator_item_ids": [str(alice_item.id)],
            "counterparty_item_ids": [str(bob_item.id)],
            "initiator_gold": 50,
            "counterparty_gold": 120,
            "idempotency_key": "trade-key-1",
            "message": "Fair swap?",
        },
        headers=alice_h,
    )
    assert create_resp.status_code == 201
    trade_data = create_resp.json()["data"]
    trade_id = trade_data["id"]
    assert trade_data["status"] == "PENDING"

    # Duplicate initiation with same idempotency key -> 409 Conflict
    dup_resp = client.post(
        "/api/v1/trades",
        json={
            "counterparty_id": str(bob.id),
            "initiator_gold": 10,
            "idempotency_key": "trade-key-1",
        },
        headers=alice_h,
    )
    assert dup_resp.status_code == 409

    # Initiator cannot accept own trade -> 403
    assert client.post(f"/api/v1/trades/{trade_id}/accept", headers=alice_h).status_code == 403

    # Counterparty accepts -> atomic swap executes
    accept_resp = client.post(f"/api/v1/trades/{trade_id}/accept", headers=bob_h)
    assert accept_resp.status_code == 200
    assert accept_resp.json()["data"]["status"] == "ACCEPTED"
    assert accept_resp.json()["data"]["resolved_at"] is not None

    # Replay / duplicate accept -> 409 Conflict
    replay_resp = client.post(f"/api/v1/trades/{trade_id}/accept", headers=bob_h)
    assert replay_resp.status_code == 409

    # Verify swapped ownership, container cleared + weight updated, and gold balances
    db_session.expire_all()
    assert db_session.get(InventoryItem, alice_item.id).user_id == bob.id  # type: ignore[union-attr]
    assert db_session.get(InventoryItem, alice_item.id).container_id is None  # type: ignore[union-attr]
    assert db_session.get(InventoryItem, bob_item.id).user_id == alice.id  # type: ignore[union-attr]
    assert db_session.get(InventoryContainer, vault.id).current_weight == 0.0  # type: ignore[union-attr]

    alice_prof = db_session.execute(select(Profile).where(Profile.user_id == alice.id)).scalar_one()
    bob_prof = db_session.execute(select(Profile).where(Profile.user_id == bob.id)).scalar_one()
    assert alice_prof.gold == 370  # 300 - 50 + 120
    assert bob_prof.gold == 330  # 400 - 120 + 50

    # Verify persistent trade_history via Module 7 endpoint
    hist_a = client.get("/api/v1/inventory/history/trades", headers=alice_h)
    assert hist_a.status_code == 200
    assert hist_a.json()["data"]["pagination"]["total"] == 2


def test_trade_validation_insufficient_currency_and_invalid_items(
    client: TestClient, db_session: Session
):
    alice, alice_h = _make_hunter(db_session, gold=50)
    bob, bob_h = _make_hunter(db_session, gold=10)
    outsider, _ = _make_hunter(db_session, gold=100)

    locked_item = _make_item(db_session, alice.id, "Locked", is_locked=True)
    bound_item = _make_item(db_session, alice.id, "Bound", bound_status=BoundStatus.SOULBOUND)
    outsider_item = _make_item(db_session, outsider.id, "Stolen")
    alice_ok = _make_item(db_session, alice.id, "Valid")

    # Self-trade -> 422
    assert client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(alice.id), "initiator_gold": 5},
        headers=alice_h,
    ).status_code == 422

    # Empty trade -> 422
    assert client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id)},
        headers=alice_h,
    ).status_code == 422

    # Mass assignment (client-supplied initiator_id / status) -> 422
    assert client.post(
        "/api/v1/trades",
        json={
            "counterparty_id": str(bob.id),
            "initiator_id": str(outsider.id),
            "initiator_gold": 5,
        },
        headers=alice_h,
    ).status_code == 422

    # Insufficient initiator gold -> 422
    assert client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id), "initiator_gold": 999},
        headers=alice_h,
    ).status_code == 422

    # Locked / soulbound items -> 422
    assert client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id), "initiator_item_ids": [str(locked_item.id)]},
        headers=alice_h,
    ).status_code == 422
    assert client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id), "initiator_item_ids": [str(bound_item.id)]},
        headers=alice_h,
    ).status_code == 422

    # Item owned by outsider -> 403
    assert client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id), "initiator_item_ids": [str(outsider_item.id)]},
        headers=alice_h,
    ).status_code == 403

    # Missing item -> 404
    assert client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id), "initiator_item_ids": [str(uuid.uuid4())]},
        headers=alice_h,
    ).status_code == 404

    # Overlapping item -> 422
    assert client.post(
        "/api/v1/trades",
        json={
            "counterparty_id": str(bob.id),
            "initiator_item_ids": [str(alice_ok.id)],
            "counterparty_item_ids": [str(alice_ok.id)],
        },
        headers=alice_h,
    ).status_code == 422

    # Counterparty lacks gold at acceptance time -> 422 & zero state changed
    trade_resp = client.post(
        "/api/v1/trades",
        json={
            "counterparty_id": str(bob.id),
            "initiator_item_ids": [str(alice_ok.id)],
            "counterparty_gold": 100,
        },
        headers=alice_h,
    )
    assert trade_resp.status_code == 201
    trade_id = trade_resp.json()["data"]["id"]
    assert client.post(f"/api/v1/trades/{trade_id}/accept", headers=bob_h).status_code == 422

    db_session.expire_all()
    assert db_session.get(InventoryItem, alice_ok.id).user_id == alice.id  # type: ignore[union-attr]
    assert db_session.get(Trade, uuid.UUID(trade_id)).status == TradeStatus.PENDING  # type: ignore[union-attr]


def test_reject_cancel_and_participant_authorization(
    client: TestClient, db_session: Session
):
    alice, alice_h = _make_hunter(db_session, gold=200)
    bob, bob_h = _make_hunter(db_session, gold=200)
    _eve, eve_h = _make_hunter(db_session, gold=200)

    # Trade 1: rejected by counterparty
    t1 = client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id), "initiator_gold": 25},
        headers=alice_h,
    ).json()["data"]["id"]

    # Outsider cannot view, accept, reject, or cancel -> 403
    assert client.get(f"/api/v1/trades/{t1}", headers=eve_h).status_code == 403
    assert client.post(f"/api/v1/trades/{t1}/accept", headers=eve_h).status_code == 403
    assert client.post(f"/api/v1/trades/{t1}/reject", headers=eve_h).status_code == 403
    assert client.post(f"/api/v1/trades/{t1}/cancel", headers=eve_h).status_code == 403

    # Initiator cannot reject -> 403
    assert client.post(f"/api/v1/trades/{t1}/reject", headers=alice_h).status_code == 403

    # Counterparty rejects -> REJECTED; subsequent accept/cancel -> 409
    assert client.post(f"/api/v1/trades/{t1}/reject", headers=bob_h).json()["data"]["status"] == "REJECTED"
    assert client.post(f"/api/v1/trades/{t1}/accept", headers=bob_h).status_code == 409
    assert client.post(f"/api/v1/trades/{t1}/cancel", headers=alice_h).status_code == 409

    # Trade 2: cancelled by initiator
    t2 = client.post(
        "/api/v1/trades",
        json={"counterparty_id": str(bob.id), "initiator_gold": 30},
        headers=alice_h,
    ).json()["data"]["id"]
    assert client.post(f"/api/v1/trades/{t2}/cancel", headers=alice_h).json()["data"]["status"] == "CANCELLED"
    assert client.post(f"/api/v1/trades/{t2}/accept", headers=bob_h).status_code == 409

    # Listing filter by role and status
    listed = client.get("/api/v1/trades?role=initiated&status=CANCELLED", headers=alice_h)
    assert listed.status_code == 200
    assert listed.json()["data"]["pagination"]["total"] == 1
    assert listed.json()["data"]["items"][0]["id"] == t2

    # Unauthenticated rejected
    assert client.get("/api/v1/trades").status_code == 401


def test_trade_accept_rolls_back_all_changes_on_mid_exchange_error(db_session: Session):
    alice, _ = _make_hunter(db_session, gold=200)
    bob, _ = _make_hunter(db_session, gold=200)
    alice_item = _make_item(db_session, alice.id, "Rollback Sword")

    svc = TradeService()
    trade = svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[alice_item.id],
        counterparty_item_ids=[],
        initiator_gold=20,
        counterparty_gold=80,
    )

    with patch.object(
        svc.repository,
        "record_trade_history",
        side_effect=RuntimeError("history write boom"),
    ):
        with pytest.raises(RuntimeError, match="history write boom"):
            svc.accept_trade(
                uow=SQLAlchemyUnitOfWork(db_session),
                trade_id=trade.id,
                actor_id=bob.id,
            )

    db_session.expire_all()
    assert db_session.get(InventoryItem, alice_item.id).user_id == alice.id  # type: ignore[union-attr]
    assert db_session.execute(select(Profile).where(Profile.user_id == alice.id)).scalar_one().gold == 200
    assert db_session.execute(select(Profile).where(Profile.user_id == bob.id)).scalar_one().gold == 200
    assert db_session.get(Trade, trade.id).status == TradeStatus.PENDING  # type: ignore[union-attr]
    assert db_session.execute(select(TradeHistory).where(TradeHistory.inventory_item_id == alice_item.id)).scalars().all() == []


def test_trade_accept_concurrent_race_sqlite_file(tmp_path):
    """Verify concurrent accept calls resolve cleanly with no double transfer."""
    from app.core.database import Base, create_db_engine

    db_url = f"sqlite:///{(tmp_path / 'trade_race.db').as_posix()}"
    eng = create_db_engine(db_url)
    Base.metadata.create_all(eng)
    sf = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    with sf() as db:
        alice, _ = _make_hunter(db, gold=100)
        bob, _ = _make_hunter(db, gold=100)
        item = _make_item(db, alice.id, "Race Gem")
        trade = TradeService().create_trade(
            uow=SQLAlchemyUnitOfWork(db),
            initiator_id=alice.id,
            counterparty_id=bob.id,
            initiator_item_ids=[item.id],
            counterparty_item_ids=[],
            initiator_gold=10,
            counterparty_gold=50,
        )
        alice_id, bob_id, item_id, trade_id = alice.id, bob.id, item.id, trade.id

    barrier = threading.Barrier(2)

    def _accept(_i: int) -> str:
        barrier.wait()
        with sf() as session:
            try:
                TradeService().accept_trade(
                    SQLAlchemyUnitOfWork(session), trade_id, bob_id
                )
                return "accepted"
            except (ConflictException, Exception):
                session.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(_accept, range(2)))

    assert outcomes.count("accepted") == 1
    with sf() as db:
        assert db.get(InventoryItem, item_id).user_id == bob_id  # type: ignore[union-attr]
        assert db.execute(select(Profile).where(Profile.user_id == alice_id)).scalar_one().gold == 140
        assert db.execute(select(Profile).where(Profile.user_id == bob_id)).scalar_one().gold == 60
        assert len(db.execute(select(TradeHistory).where(TradeHistory.inventory_item_id == item_id)).scalars().all()) == 1
    eng.dispose()
