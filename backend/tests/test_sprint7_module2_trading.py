"""Sprint 7 Module 2 tests: receiver capacity enforcement and automatic trade expiration."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, create_db_engine
from app.core.exceptions import ConflictException
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.inventory import InventoryContainer
from app.models.item import ContainerType, ContainerVisibility, ItemCategory
from app.models.trade import Trade, TradeStatus
from app.models.user import InventoryItem, ItemType, Profile, User
from app.scheduler.bootstrap import SchedulerBootstrap
from app.services.inventory_query_service import InventoryQueryService
from app.services.trade_service import TradeService


def _make_hunter(db: Session, gold: int = 500) -> User:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"m2_{suffix}",
        email=f"m2_{suffix}@levelup.ai",
        hashed_password="hashed_password",
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=10, power_score=100, gold=gold))
    db.commit()
    db.refresh(user)
    return user


def _make_item(
    db: Session,
    owner_id: uuid.UUID,
    name: str,
    weight: float = 1.0,
    quantity: int = 1,
) -> InventoryItem:
    item = InventoryItem(
        user_id=owner_id,
        item_name=name,
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=quantity,
        weight=weight,
        tradeable=True,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def test_receiver_weight_capacity_exceeded_rolls_back_atomically(db_session: Session):
    alice = _make_hunter(db_session, gold=100)
    bob = _make_hunter(db_session, gold=100)
    heavy_item = _make_item(db_session, alice.id, "Titan Greatsword", weight=60.0)
    _make_item(db_session, bob.id, "Existing Anvil", weight=50.0)

    svc = TradeService()
    trade = svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[heavy_item.id],
        counterparty_item_ids=[],
        initiator_gold=10,
        counterparty_gold=20,
    )

    with pytest.raises(ConflictException) as exc_info:
        svc.accept_trade(SQLAlchemyUnitOfWork(db_session), trade.id, bob.id)
    assert exc_info.value.code == "WEIGHT_CAPACITY_EXCEEDED"

    db_session.expire_all()
    assert db_session.get(InventoryItem, heavy_item.id).user_id == alice.id  # type: ignore[union-attr]
    assert db_session.execute(select(Profile).where(Profile.user_id == alice.id)).scalar_one().gold == 100
    assert db_session.execute(select(Profile).where(Profile.user_id == bob.id)).scalar_one().gold == 100
    assert db_session.get(Trade, trade.id).status == TradeStatus.PENDING  # type: ignore[union-attr]


def test_receiver_slot_capacity_exceeded_and_change_between_create_and_accept(
    db_session: Session,
):
    alice = _make_hunter(db_session, gold=100)
    bob = _make_hunter(db_session, gold=100)
    offered = _make_item(db_session, alice.id, "Extra Ring", weight=0.5)

    # Bob has a PLAYER_INVENTORY container capped at 2 slots
    bob_inv = InventoryContainer(
        owner_id=bob.id,
        name="Bob Pack",
        container_type=ContainerType.PLAYER_INVENTORY,
        visibility=ContainerVisibility.PRIVATE,
        slot_capacity=2,
        item_capacity=2,
        max_weight=100.0,
        weight_capacity=100.0,
    )
    db_session.add(bob_inv)
    db_session.commit()

    # Bob starts with 1 slot used -> trade creation succeeds
    _make_item(db_session, bob.id, "Bob Slot 1", weight=1.0)
    svc = TradeService()
    trade = svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[offered.id],
        counterparty_item_ids=[],
        counterparty_gold=15,
    )

    # Before acceptance, Bob fills his 2nd (final) slot
    _make_item(db_session, bob.id, "Bob Slot 2", weight=1.0)

    with pytest.raises(ConflictException) as exc_info:
        svc.accept_trade(SQLAlchemyUnitOfWork(db_session), trade.id, bob.id)
    assert exc_info.value.code == "INVENTORY_CAPACITY_EXCEEDED"

    db_session.expire_all()
    assert db_session.get(InventoryItem, offered.id).user_id == alice.id  # type: ignore[union-attr]
    assert db_session.get(Trade, trade.id).status == TradeStatus.PENDING  # type: ignore[union-attr]


def test_successful_trade_within_default_capacity_when_items_exchanged(
    db_session: Session,
):
    alice = _make_hunter(db_session, gold=100)
    bob = _make_hunter(db_session, gold=100)
    # Bob at 95kg gives 20kg item and receives 24kg item -> net 99kg <= 100kg DEFAULT_MAX_WEIGHT
    alice_item = _make_item(db_session, alice.id, "Incoming 24kg", weight=24.0)
    bob_out = _make_item(db_session, bob.id, "Outgoing 20kg", weight=20.0)
    _make_item(db_session, bob.id, "Bob Ballast", weight=75.0)
    assert InventoryQueryService.DEFAULT_MAX_WEIGHT == 100.0

    svc = TradeService()
    trade = svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[alice_item.id],
        counterparty_item_ids=[bob_out.id],
    )
    accepted = svc.accept_trade(SQLAlchemyUnitOfWork(db_session), trade.id, bob.id)
    assert accepted.status == TradeStatus.ACCEPTED


def test_trade_expiration_job_is_idempotent_and_blocks_accept_reject_cancel(
    db_session: Session,
):
    alice = _make_hunter(db_session, gold=200)
    bob = _make_hunter(db_session, gold=200)
    svc = TradeService()

    # Trade expires in 10 seconds
    trade_exp = svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[],
        counterparty_item_ids=[],
        initiator_gold=25,
        expires_in_seconds=10,
    )
    future_trade = svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[],
        counterparty_item_ids=[],
        initiator_gold=15,
        expires_in_seconds=3600,
    )
    assert trade_exp.expires_at is not None

    past_due = datetime.now(timezone.utc) + timedelta(seconds=60)
    # First sweep expires 1 trade; repeated sweep expires 0 (idempotent)
    assert svc.expire_due_trades(SQLAlchemyUnitOfWork(db_session), now=past_due) == 1
    assert svc.expire_due_trades(SQLAlchemyUnitOfWork(db_session), now=past_due) == 0

    db_session.expire_all()
    assert db_session.get(Trade, trade_exp.id).status == TradeStatus.EXPIRED  # type: ignore[union-attr]
    assert db_session.get(Trade, future_trade.id).status == TradeStatus.PENDING  # type: ignore[union-attr]

    # Expired trade cannot be accepted, rejected, or cancelled
    with pytest.raises(ConflictException):
        svc.accept_trade(SQLAlchemyUnitOfWork(db_session), trade_exp.id, bob.id)
    with pytest.raises(ConflictException):
        svc.reject_trade(SQLAlchemyUnitOfWork(db_session), trade_exp.id, bob.id)
    with pytest.raises(ConflictException):
        svc.cancel_trade(SQLAlchemyUnitOfWork(db_session), trade_exp.id, alice.id)

    # Past-due PENDING trade attempted directly via accept/reject/cancel auto-expires and commits
    past_due_2 = svc.create_trade(
        uow=SQLAlchemyUnitOfWork(db_session),
        initiator_id=alice.id,
        counterparty_id=bob.id,
        initiator_item_ids=[],
        counterparty_item_ids=[],
        initiator_gold=10,
        expires_in_seconds=5,
    )
    with pytest.raises(ConflictException) as exc_info:
        svc.accept_trade(
            SQLAlchemyUnitOfWork(db_session),
            past_due_2.id,
            bob.id,
            now=datetime.now(timezone.utc) + timedelta(seconds=30),
        )
    assert exc_info.value.code == "TRADE_EXPIRED"
    db_session.expire_all()
    assert db_session.get(Trade, past_due_2.id).status == TradeStatus.EXPIRED  # type: ignore[union-attr]


def test_accept_racing_expiration_and_scheduler_registration(tmp_path):
    """Concurrent accept vs expire leaves trade in exactly one terminal state."""
    bootstrap = SchedulerBootstrap(outbox_enabled=False)
    assert "trade_expiration" in bootstrap.scheduler._registered_jobs

    db_url = f"sqlite:///{(tmp_path / 'trade_exp_race.db').as_posix()}"
    eng = create_db_engine(db_url)
    Base.metadata.create_all(eng)
    sf = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    with sf() as db:
        alice = _make_hunter(db, gold=100)
        bob = _make_hunter(db, gold=100)
        trade = TradeService().create_trade(
            uow=SQLAlchemyUnitOfWork(db),
            initiator_id=alice.id,
            counterparty_id=bob.id,
            initiator_item_ids=[],
            counterparty_item_ids=[],
            initiator_gold=20,
            expires_in_seconds=1,
        )
        alice_id, bob_id, trade_id = alice.id, bob.id, trade.id

    at_expiry = datetime.now(timezone.utc) + timedelta(seconds=10)
    barrier = threading.Barrier(2)

    def _run_accept() -> str:
        barrier.wait()
        with sf() as s:
            try:
                TradeService().accept_trade(
                    SQLAlchemyUnitOfWork(s), trade_id, bob_id, now=at_expiry
                )
                return "accepted"
            except Exception:
                return "blocked"

    def _run_expire() -> str:
        barrier.wait()
        with sf() as s:
            try:
                count = TradeService().expire_due_trades(
                    SQLAlchemyUnitOfWork(s), now=at_expiry
                )
                return f"expired:{count}"
            except Exception:
                return "expire_blocked"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_accept = pool.submit(_run_accept)
        f_expire = pool.submit(_run_expire)
        res_accept = f_accept.result()
        res_expire = f_expire.result()

    assert res_accept == "blocked"
    assert res_expire in ("expired:1", "expired:0")
    with sf() as db:
        assert db.get(Trade, trade_id).status == TradeStatus.EXPIRED  # type: ignore[union-attr]
        assert db.execute(select(Profile).where(Profile.user_id == alice_id)).scalar_one().gold == 100
        assert db.execute(select(Profile).where(Profile.user_id == bob_id)).scalar_one().gold == 100
    eng.dispose()
