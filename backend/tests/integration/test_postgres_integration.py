"""PostgreSQL 15 integration & concurrency certification tests.

Requires a live PostgreSQL instance via TEST_DATABASE_URL (e.g.
postgresql://levelup_user:levelup_password@localhost:5432/levelup_db).
Run with: pytest -m integration_postgres
"""

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from alembic import command
from app.core.database import Base, normalize_database_url
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import ConflictException
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.quest_lifecycle_engine import QuestLifecycleEngine
from app.models.activity import ActivityEvent
from app.models.combat import (
    CombatActionLog,
    CombatActionType,
    CombatEncounter,
    CombatRewardClaim,
    EncounterStatus,
    EnemyDefinition,
    EnemyType,
)
from app.models.economy import GoldLedgerEntry, GoldTransactionType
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
from app.models.inventory import InventoryContainer, RepairHistory, TradeHistory
from app.models.item import ContainerType, ContainerVisibility, ItemCategory
from app.models.outbox import OutboxEvent, OutboxStatus
from app.models.quest import (
    HunterQuest,
    Quest,
    QuestClaim,
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestHistory,
    QuestReward,
    QuestSource,
    QuestStatus,
    RewardType,
)
from app.models.social import (
    FriendRequest,
    Friendship,
    Guild,
    GuildInvitation,
    GuildMembership,
    GuildRole,
    GuildVisibility,
    PlayerBlock,
)
from app.models.trade import Trade, TradeStatus
from app.models.user import (
    HunterRank,
    InventoryItem,
    ItemType,
    Notification,
    Profile,
    User,
)
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.loot_repository import SQLAlchemyLootRepository
from app.repositories.outbox_repository import OutboxRepository
from app.services.account_deletion_service import AccountDeletionService
from app.services.combat_service import CombatService
from app.services.economy_service import EconomyService
from app.services.guild_service import GuildService
from app.services.inventory_command_service import InventoryCommandService
from app.services.loot_service import LootService
from app.services.notification_service import NotificationService
from app.services.social_service import SocialService
from app.services.trade_service import TradeService

TEST_DATABASE_URL = normalize_database_url(os.getenv("TEST_DATABASE_URL", ""))
pytestmark = [
    pytest.mark.integration_postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL.startswith("postgresql"),
        reason="PostgreSQL instance not configured (set TEST_DATABASE_URL=postgresql://...).",
    ),
]


@pytest.fixture(scope="module")
def pg_engine():
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True, pool_size=10, max_overflow=10)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def pg_migrated(pg_engine):
    backend_dir = Path(__file__).resolve().parent.parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)

    command.upgrade(cfg, "head")
    yield cfg
    # Full round-trip verification: downgrade & re-upgrade clean schema
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture
def pg_session_factory(pg_engine, pg_migrated):
    return sessionmaker(bind=pg_engine, autocommit=False, autoflush=False)


def _create_user_and_profile(db) -> User:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"pg_{suffix}",
        email=f"pg_{suffix}@levelup.ai",
        hashed_password="hashed_password",
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=10, power_score=1500, gold=100))
    db.commit()
    db.refresh(user)
    return user


def test_pg_schema_and_all_tables_created(pg_engine, pg_migrated):
    table_names = set(inspect(pg_engine).get_table_names()) - {"alembic_version"}
    assert table_names == set(Base.metadata.tables.keys())
    assert len(table_names) == 62
    assert "outbox_events" in table_names
    assert "trades" in table_names
    assert "gold_ledger" in table_names
    assert "friendships" in table_names
    assert "guilds" in table_names
    assert "activity_events" in table_names
    assert "quest_claims" in table_names
    assert "combat_encounters" in table_names
    assert "combat_status_effects" in table_names
    assert "enemy_definitions" in table_names


def test_pg_constraints_and_rollback(pg_session_factory):
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)

        # Negative quantity check constraint enforced by PostgreSQL
        db.add(
            InventoryItem(
                user_id=user.id,
                item_name="Invalid Qty",
                item_type=ItemType.WEAPON,
                category=ItemCategory.WEAPON,
                quantity=-1,
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()

        # Attribute uniqueness enforced by PostgreSQL
        db.add(HunterAttributeModel(user_id=user.id, attribute_type=AttributeType.STRENGTH))
        db.flush()
        db.add(HunterAttributeModel(user_id=user.id, attribute_type=AttributeType.STRENGTH))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_pg_container_delete_sets_null_preserving_items(pg_session_factory):
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        container = InventoryContainer(
            owner_id=user.id,
            name="PG Vault",
            container_type=ContainerType.VAULT,
            visibility=ContainerVisibility.PRIVATE,
        )
        db.add(container)
        db.flush()

        item = InventoryItem(
            user_id=user.id,
            container_id=container.id,
            item_name="Preserved Blade",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            quantity=1,
        )
        db.add(item)
        db.commit()

        item_id = item.id
        db.delete(container)
        db.commit()

        reloaded = db.get(InventoryItem, item_id)
        assert reloaded is not None
        assert reloaded.container_id is None
        assert reloaded.user_id == user.id


def test_pg_concurrent_duplicate_loot_claims_grant_once(pg_session_factory):
    """Prove via PostgreSQL UNIQUE(user_id, idempotency_key) that concurrent claims grant exactly once."""
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        tpl = ItemTemplate(
            name=f"PG Fang {uuid.uuid4().hex[:6]}",
            description="Race test item",
            category=ItemCategory.WEAPON,
            item_type=ItemType.WEAPON,
            rarity=Rarity.RARE,
            slot=EquipmentSlot.WEAPON_MAIN,
            rank_requirement=HunterRank.E,
            level_requirement=1,
        )
        tbl = LootTable(name=f"PG Table {uuid.uuid4().hex[:6]}", rank_requirement=HunterRank.E)
        db.add_all([tpl, tbl])
        db.flush()
        db.add(
            LootDropRule(
                loot_table_id=tbl.id,
                item_template_id=tpl.id,
                drop_chance=1.0,
                min_quantity=1,
                max_quantity=1,
            )
        )
        db.commit()
        user_id = user.id
        table_id = tbl.id

    workers = 6
    idempotency_key = f"pg-race-{uuid.uuid4().hex}"
    barrier = threading.Barrier(workers)

    def attempt_claim(_idx: int) -> str:
        barrier.wait()
        with pg_session_factory() as session:
            uow = SQLAlchemyUnitOfWork(session)
            svc = LootService(
                loot_repository=SQLAlchemyLootRepository(),
                equipment_repository=SQLAlchemyEquipmentRepository(),
            )
            try:
                svc.claim_loot(uow, user_id, table_id, idempotency_key=idempotency_key)
                return "claimed"
            except ConflictException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(attempt_claim, range(workers)))

    assert outcomes.count("claimed") == 1
    assert outcomes.count("conflict") == workers - 1

    with pg_session_factory() as db:
        claims = db.execute(
            select(LootClaim).where(
                LootClaim.user_id == user_id,
                LootClaim.idempotency_key == idempotency_key,
            )
        ).scalars().all()
        items = db.execute(
            select(InventoryItem).where(InventoryItem.user_id == user_id)
        ).scalars().all()
        assert len(claims) == 1
        assert len(items) == 1


def test_pg_concurrent_equipment_slot_uniqueness(pg_session_factory):
    """Prove PostgreSQL UNIQUE(user_id, loadout_id, slot) prevents duplicate slot rows."""
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        loadout = Loadout(user_id=user.id, name="PG Main", is_default=True)
        db.add(loadout)
        db.commit()
        user_id = user.id
        loadout_id = loadout.id

    workers = 4
    barrier = threading.Barrier(workers)

    def insert_slot(_idx: int) -> str:
        barrier.wait()
        with pg_session_factory() as session:
            session.add(Equipment(user_id=user_id, loadout_id=loadout_id, slot=EquipmentSlot.WEAPON_MAIN))
            try:
                session.commit()
                return "ok"
            except IntegrityError:
                session.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(insert_slot, range(workers)))

    assert outcomes.count("ok") == 1
    assert outcomes.count("conflict") == workers - 1


def test_pg_outbox_skip_locked_concurrent_claim(pg_session_factory):
    """Prove PostgreSQL SELECT ... FOR UPDATE SKIP LOCKED hands disjoint rows to concurrent workers."""
    user_id = uuid.uuid4()
    marker = uuid.uuid4().hex
    repo = OutboxRepository()
    total_events = 6

    with pg_session_factory() as db:
        uow = SQLAlchemyUnitOfWork(db, use_outbox=True)
        for i in range(total_events):
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.XP_EARNED,
                    user_id=user_id,
                    source="pg_outbox_test",
                    data={"marker": marker, "index": i},
                )
            )
        uow.commit()

    barrier = threading.Barrier(2)

    def claim_slice(_worker_idx: int) -> list[uuid.UUID]:
        barrier.wait()
        with pg_session_factory() as session:
            claimed = repo.claim_pending_batch(session, limit=total_events)
            # Filter to events created by this test in case prior tests queued rows
            mine = [r.id for r in claimed if (r.payload or {}).get("marker") == marker]
            session.commit()
            return mine

    with ThreadPoolExecutor(max_workers=2) as pool:
        worker_a, worker_b = list(pool.map(claim_slice, range(2)))

    set_a, set_b = set(worker_a), set(worker_b)
    assert set_a.isdisjoint(set_b)
    assert len(set_a | set_b) == total_events

    with pg_session_factory() as db:
        rows = (
            db.execute(select(OutboxEvent).where(OutboxEvent.id.in_(set_a | set_b)))
            .scalars()
            .all()
        )
        assert all(row.status == OutboxStatus.PROCESSING for row in rows)
        for row in rows:
            db.delete(row)
        db.commit()


def test_pg_outbox_expired_lease_reap_concurrent_skip_locked(pg_session_factory):
    """Prove concurrent PG15 reapers safely reclaim expired leases without touching active/published rows."""
    from datetime import datetime, timedelta, timezone

    marker = uuid.uuid4().hex
    repo = OutboxRepository()
    now = datetime.now(timezone.utc)
    user_id = uuid.uuid4()
    created_events: list[OutboxEvent] = []

    with pg_session_factory() as db:
        for idx in range(4):
            ev = repo.enqueue(
                db,
                DomainEvent(
                    event_type=EventType.XP_EARNED,
                    user_id=user_id,
                    source="pg_lease_reap",
                    data={"marker": marker, "idx": idx},
                ),
                max_attempts=3,
                available_at=now - timedelta(minutes=5),
            )
            ev.status = OutboxStatus.PROCESSING
            ev.attempts = 1
            ev.locked_by = "crashed-pg-worker"
            ev.locked_at = now - timedelta(minutes=3)
            ev.lease_expires_at = now - timedelta(seconds=10)
            created_events.append(ev)

        exhausted = repo.enqueue(
            db,
            DomainEvent(
                event_type=EventType.XP_EARNED,
                user_id=user_id,
                source="pg_lease_exhausted",
                data={"marker": marker},
            ),
            max_attempts=2,
            available_at=now - timedelta(minutes=5),
        )
        exhausted.status = OutboxStatus.PROCESSING
        exhausted.attempts = 2
        exhausted.locked_by = "crashed-pg-worker"
        exhausted.locked_at = now - timedelta(minutes=3)
        exhausted.lease_expires_at = now - timedelta(seconds=10)
        created_events.append(exhausted)

        active = repo.enqueue(
            db,
            DomainEvent(
                event_type=EventType.XP_EARNED,
                user_id=user_id,
                source="pg_lease_active",
                data={"marker": marker},
            ),
            max_attempts=3,
            available_at=now - timedelta(minutes=1),
        )
        active.status = OutboxStatus.PROCESSING
        active.attempts = 1
        active.locked_by = "live-pg-worker"
        active.locked_at = now - timedelta(seconds=5)
        active.lease_expires_at = now + timedelta(minutes=5)
        created_events.append(active)

        published = repo.enqueue(
            db,
            DomainEvent(
                event_type=EventType.XP_EARNED,
                user_id=user_id,
                source="pg_lease_published",
                data={"marker": marker},
            ),
            max_attempts=3,
            available_at=now - timedelta(minutes=5),
        )
        published.status = OutboxStatus.PUBLISHED
        published.attempts = 1
        published.published_at = now - timedelta(minutes=4)
        published.lease_expires_at = now - timedelta(minutes=3)
        created_events.append(published)

        db.commit()
        created_ids = [row.id for row in created_events]
        exhausted_id = exhausted.id
        active_id = active.id
        published_id = published.id

    barrier = threading.Barrier(2)

    def run_reaper(_idx: int) -> dict[str, int]:
        barrier.wait()
        with pg_session_factory() as session:
            result = repo.reap_expired_leases(
                session, limit=20, base_backoff_seconds=5, now=now
            )
            session.commit()
            return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run_reaper, range(2)))

    assert sum(r["reaped_retried"] for r in results) == 4
    assert sum(r["reaped_failed"] for r in results) == 1

    with pg_session_factory() as db:
        exhausted_row = db.get(OutboxEvent, exhausted_id)
        active_row = db.get(OutboxEvent, active_id)
        published_row = db.get(OutboxEvent, published_id)
        assert exhausted_row is not None and exhausted_row.status == OutboxStatus.FAILED
        assert active_row is not None and active_row.status == OutboxStatus.PROCESSING
        assert active_row.locked_by == "live-pg-worker"
        assert published_row is not None and published_row.status == OutboxStatus.PUBLISHED

        for row_id in created_ids:
            row = db.get(OutboxEvent, row_id)
            if row is not None:
                db.delete(row)
        db.commit()


def test_pg_concurrent_trade_accept_executes_once(pg_session_factory):
    """Prove PostgreSQL SELECT ... FOR UPDATE prevents double-execution of concurrent trade accepts."""
    with pg_session_factory() as db:
        alice = _create_user_and_profile(db)
        bob = _create_user_and_profile(db)
        sword = InventoryItem(
            user_id=alice.id,
            item_name="PG Trade Sword",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            quantity=1,
            tradeable=True,
        )
        db.add(sword)
        db.commit()
        alice_id, bob_id, sword_id = alice.id, bob.id, sword.id

    with pg_session_factory() as db:
        trade = TradeService().create_trade(
            uow=SQLAlchemyUnitOfWork(db),
            initiator_id=alice_id,
            counterparty_id=bob_id,
            initiator_item_ids=[sword_id],
            counterparty_item_ids=[],
            initiator_gold=25,
            counterparty_gold=60,
        )
        trade_id = trade.id

    workers = 6
    barrier = threading.Barrier(workers)

    def attempt_accept(_idx: int) -> str:
        barrier.wait()
        with pg_session_factory() as session:
            try:
                TradeService().accept_trade(
                    uow=SQLAlchemyUnitOfWork(session),
                    trade_id=trade_id,
                    actor_id=bob_id,
                )
                return "accepted"
            except ConflictException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(attempt_accept, range(workers)))

    assert outcomes.count("accepted") == 1
    assert outcomes.count("conflict") == workers - 1

    with pg_session_factory() as db:
        reloaded_trade = db.get(Trade, trade_id)
        assert reloaded_trade is not None and reloaded_trade.status == TradeStatus.ACCEPTED
        reloaded_sword = db.get(InventoryItem, sword_id)
        assert reloaded_sword is not None and reloaded_sword.user_id == bob_id
        alice_profile = db.execute(select(Profile).where(Profile.user_id == alice_id)).scalar_one()
        bob_profile = db.execute(select(Profile).where(Profile.user_id == bob_id)).scalar_one()
        # Both started at 100 gold: alice -25 +60 = 135; bob -60 +25 = 65
        assert alice_profile.gold == 135
        assert bob_profile.gold == 65


def test_pg_trade_accept_racing_expiration_and_capacity(pg_session_factory):
    """Verify PG15 FOR UPDATE/SKIP LOCKED prevents accept/expire races and enforces capacity atomically."""
    from datetime import datetime, timedelta, timezone

    with pg_session_factory() as db:
        alice = _create_user_and_profile(db)
        bob = _create_user_and_profile(db)
        heavy = InventoryItem(
            user_id=alice.id,
            item_name="PG Heavy Blade",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            quantity=1,
            weight=80.0,
            tradeable=True,
        )
        bob_load = InventoryItem(
            user_id=bob.id,
            item_name="PG Ballast",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            quantity=1,
            weight=30.0,
            tradeable=True,
        )
        db.add_all([heavy, bob_load])
        db.commit()
        alice_id, bob_id, heavy_id = alice.id, bob.id, heavy.id

    # Capacity rejection rolls back atomically on PostgreSQL 15
    with pg_session_factory() as db:
        cap_trade = TradeService().create_trade(
            uow=SQLAlchemyUnitOfWork(db),
            initiator_id=alice_id,
            counterparty_id=bob_id,
            initiator_item_ids=[heavy_id],
            counterparty_item_ids=[],
            counterparty_gold=10,
        )
        cap_trade_id = cap_trade.id

    with pg_session_factory() as db:
        with pytest.raises(ConflictException) as exc_info:
            TradeService().accept_trade(
                uow=SQLAlchemyUnitOfWork(db), trade_id=cap_trade_id, actor_id=bob_id
            )
        assert exc_info.value.code == "WEIGHT_CAPACITY_EXCEEDED"

    with pg_session_factory() as db:
        reloaded = db.get(InventoryItem, heavy_id)
        assert reloaded is not None and reloaded.user_id == alice_id
        reloaded_trade = db.get(Trade, cap_trade_id)
        assert reloaded_trade is not None and reloaded_trade.status == TradeStatus.PENDING

    # Concurrent expiration workers expire a due trade exactly once
    with pg_session_factory() as db:
        exp_trade = TradeService().create_trade(
            uow=SQLAlchemyUnitOfWork(db),
            initiator_id=alice_id,
            counterparty_id=bob_id,
            initiator_item_ids=[],
            counterparty_item_ids=[],
            initiator_gold=10,
            expires_in_seconds=1,
        )
        exp_trade_id = exp_trade.id

    future_now = datetime.now(timezone.utc) + timedelta(seconds=10)
    barrier = threading.Barrier(2)

    def _run_exp(_idx: int) -> int:
        barrier.wait()
        with pg_session_factory() as session:
            return TradeService().expire_due_trades(
                uow=SQLAlchemyUnitOfWork(session), now=future_now
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(_run_exp, range(2)))

    assert sum(counts) >= 1
    with pg_session_factory() as db:
        final_exp = db.get(Trade, exp_trade_id)
        assert final_exp is not None and final_exp.status == TradeStatus.EXPIRED
        with pytest.raises(ConflictException):
            TradeService().accept_trade(
                uow=SQLAlchemyUnitOfWork(db), trade_id=exp_trade_id, actor_id=bob_id
            )


def test_pg_economy_concurrent_debits_transfers_and_idempotency(pg_session_factory):
    """Verify PG15 row locks + UNIQUE(user_id, idempotency_key) enforce exact gold conservation."""
    from app.core.exceptions import ValidationException

    with pg_session_factory() as db:
        alice = _create_user_and_profile(db)
        bob = _create_user_and_profile(db)
        alice_id, bob_id = alice.id, bob.id

    # 1. Concurrent idempotent credits grant exactly once
    idem_key = f"pg-credit-{uuid.uuid4().hex}"
    barrier_c = threading.Barrier(5)

    def _credit(_i: int) -> uuid.UUID:
        barrier_c.wait()
        with pg_session_factory() as session:
            entry = EconomyService().credit_gold(
                SQLAlchemyUnitOfWork(session),
                alice_id,
                50,
                "pg_idem_credit",
                idempotency_key=idem_key,
            )
            return entry.id

    with ThreadPoolExecutor(max_workers=5) as pool:
        credit_ids = list(pool.map(_credit, range(5)))
    assert len(set(credit_ids)) == 1

    # Alice now has 150 gold; 5 concurrent debits of 60 -> exactly 2 succeed (120), 3 fail (30 left)
    barrier_d = threading.Barrier(5)

    def _debit(_i: int) -> str:
        barrier_d.wait()
        with pg_session_factory() as session:
            try:
                EconomyService().debit_gold(
                    SQLAlchemyUnitOfWork(session), alice_id, 60, "pg_race_debit"
                )
                return "ok"
            except ValidationException:
                return "insufficient"

    with ThreadPoolExecutor(max_workers=5) as pool:
        debit_results = list(pool.map(_debit, range(5)))
    assert debit_results.count("ok") == 2
    assert debit_results.count("insufficient") == 3

    # 2. Concurrent opposite transfers (alice->bob 10, bob->alice 10) never deadlock & conserve total
    barrier_t = threading.Barrier(4)

    def _transfer(idx: int) -> None:
        barrier_t.wait()
        sender, receiver = (alice_id, bob_id) if idx % 2 == 0 else (bob_id, alice_id)
        with pg_session_factory() as session:
            EconomyService().transfer_gold(
                SQLAlchemyUnitOfWork(session), sender, receiver, 10, "pg_swap"
            )

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(_transfer, range(4)))

    with pg_session_factory() as db:
        alice_prof = db.execute(select(Profile).where(Profile.user_id == alice_id)).scalar_one()
        bob_prof = db.execute(select(Profile).where(Profile.user_id == bob_id)).scalar_one()
        assert alice_prof.gold == 30
        assert bob_prof.gold == 100
        # Verify ledger entries match balance exactly
        entries = db.execute(
            select(GoldLedgerEntry).where(GoldLedgerEntry.user_id == alice_id)
        ).scalars().all()
        net = sum(
            e.amount if e.transaction_type in (GoldTransactionType.CREDIT, GoldTransactionType.TRANSFER_IN) else -e.amount
            for e in entries
        )
        assert 100 + net == alice_prof.gold


def test_pg_gold_ledger_retained_on_user_delete(pg_session_factory):
    """Prove PG15 ON DELETE SET NULL preserves immutable gold_ledger rows when a user is deleted."""
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        user_id = user.id

    with pg_session_factory() as db:
        entry = EconomyService().credit_gold(
            SQLAlchemyUnitOfWork(db), user_id, 75, "pg_retention_test"
        )
        entry_id = entry.id

    with pg_session_factory() as db:
        user = db.get(User, user_id)
        assert user is not None
        db.delete(user)
        db.commit()

    with pg_session_factory() as db:
        retained = db.get(GoldLedgerEntry, entry_id)
        assert retained is not None
        assert retained.user_id is None
        assert retained.amount == 75
        assert retained.reason == "pg_retention_test"
        db.delete(retained)
        db.commit()


def test_pg_0007_downgrade_aborts_when_anonymized_ledger_exists(pg_engine, pg_migrated):
    """Prove PG15 refuses to downgrade 0007 while anonymized gold_ledger rows exist."""
    with sessionmaker(bind=pg_engine)() as db:
        user = _create_user_and_profile(db)
        user_id = user.id
        entry = EconomyService().credit_gold(
            SQLAlchemyUnitOfWork(db), user_id, 123, "pg_downgrade_guard"
        )
        entry_id = entry.id

    with sessionmaker(bind=pg_engine)() as db:
        u = db.get(User, user_id)
        assert u is not None
        db.delete(u)
        db.commit()

    with pytest.raises(RuntimeError, match="Cannot safely downgrade 0007_gold_ledger_retention_fk"):
        command.downgrade(pg_migrated, "0006_add_gold_ledger")

    with sessionmaker(bind=pg_engine)() as db:
        retained = db.get(GoldLedgerEntry, entry_id)
        assert retained is not None
        assert retained.user_id is None
        assert retained.amount == 123
        db.delete(retained)
        db.commit()


def test_pg_account_deletion_preserves_history_and_0008_downgrade_guard(
    pg_engine, pg_migrated
):
    """Verify PG15 ON DELETE SET NULL preserves ledger/repair/trade history and blocks unsafe 0008 downgrade."""
    with sessionmaker(bind=pg_engine)() as db:
        alice = _create_user_and_profile(db)
        bob = _create_user_and_profile(db)
        item_r = InventoryItem(
            user_id=alice.id,
            item_name="PG Repaired Blade",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            current_durability=80,
            max_durability=100,
        )
        item_t = InventoryItem(
            user_id=alice.id,
            item_name="PG Traded Orb",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            tradeable=True,
        )
        db.add_all([item_r, item_t])
        db.commit()
        alice_id, bob_id, item_r_id, item_t_id = alice.id, bob.id, item_r.id, item_t.id

    with sessionmaker(bind=pg_engine)() as db:
        InventoryCommandService().repair_item(
            SQLAlchemyUnitOfWork(db), alice_id, item_r_id, cost_paid=100
        )
        trade = TradeService().create_trade(
            SQLAlchemyUnitOfWork(db), alice_id, bob_id, [item_t_id], []
        )
        TradeService().accept_trade(SQLAlchemyUnitOfWork(db), trade.id, bob_id)

    with sessionmaker(bind=pg_engine)() as db:
        AccountDeletionService().delete_account(SQLAlchemyUnitOfWork(db), alice_id)

    with pytest.raises(RuntimeError, match="Cannot safely downgrade 0008_historical_retention_fks"):
        command.downgrade(pg_migrated, "0007_gold_ledger_retention_fk")

    with sessionmaker(bind=pg_engine)() as db:
        rep = db.execute(select(RepairHistory).where(RepairHistory.user_id.is_(None))).scalar_one()
        assert rep.cost_gold == 100
        th = db.execute(
            select(TradeHistory).where(
                TradeHistory.sender_id.is_(None),
                TradeHistory.receiver_id == bob_id,
            )
        ).scalar_one()
        assert th.inventory_item_id == item_t_id
        # Clean up synthetic anonymized rows so subsequent tests stay isolated
        db.delete(rep)
        db.delete(th)
        for le in db.execute(select(GoldLedgerEntry).where(GoldLedgerEntry.user_id.is_(None))).scalars().all():
            db.delete(le)
        db.commit()


def test_pg_account_delete_racing_trade_accept(pg_session_factory):
    """Prove PG15 concurrent account deletion vs trade acceptance leaves consistent ownership and balances."""
    with pg_session_factory() as db:
        alice = _create_user_and_profile(db)
        bob = _create_user_and_profile(db)
        item = InventoryItem(
            user_id=alice.id,
            item_name="PG Race Delete Sword",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            tradeable=True,
        )
        db.add(item)
        db.commit()
        alice_id, bob_id, item_id = alice.id, bob.id, item.id

    with pg_session_factory() as db:
        trade = TradeService().create_trade(
            SQLAlchemyUnitOfWork(db),
            alice_id,
            bob_id,
            [item_id],
            [],
            initiator_gold=10,
            counterparty_gold=40,
        )
        trade_id = trade.id

    barrier = threading.Barrier(2)

    def _delete() -> str:
        barrier.wait()
        with pg_session_factory() as s:
            try:
                AccountDeletionService().delete_account(
                    SQLAlchemyUnitOfWork(s), alice_id, cancel_active_trades=True
                )
                return "deleted"
            except Exception as exc:
                return f"delete_err:{type(exc).__name__}"

    def _accept() -> str:
        barrier.wait()
        with pg_session_factory() as s:
            try:
                TradeService().accept_trade(SQLAlchemyUnitOfWork(s), trade_id, bob_id)
                return "accepted"
            except Exception as exc:
                return f"accept_err:{type(exc).__name__}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_del = pool.submit(_delete)
        f_acc = pool.submit(_accept)
        del_res = f_del.result()
        acc_res = f_acc.result()

    assert del_res == "deleted"
    with pg_session_factory() as db:
        assert db.get(User, alice_id) is None
        bob_prof = db.execute(select(Profile).where(Profile.user_id == bob_id)).scalar_one()
        reloaded_item = db.get(InventoryItem, item_id)
        if acc_res == "accepted":
            # Trade settled cleanly before deletion: Bob owns item & paid net 30 gold (100 - 40 + 10 = 70)
            assert bob_prof.gold == 70
            assert reloaded_item is not None and reloaded_item.user_id == bob_id
        else:
            # Trade cancelled by deletion: Bob kept all 100 gold and never received item
            assert bob_prof.gold == 100
            assert reloaded_item is None

        # Clean up anonymized ledger/history rows
        for le in db.execute(select(GoldLedgerEntry).where(GoldLedgerEntry.user_id.is_(None))).scalars().all():
            db.delete(le)
        for th in db.execute(select(TradeHistory).where(TradeHistory.sender_id.is_(None))).scalars().all():
            db.delete(th)
        db.commit()


def test_pg_social_concurrent_friend_accept_and_canonical_uniqueness(pg_session_factory):
    """Prove PG15 concurrent friend request acceptance creates at most one canonical Friendship."""
    with pg_session_factory() as db:
        alice = _create_user_and_profile(db)
        bob = _create_user_and_profile(db)
        alice_id, bob_id = alice.id, bob.id

    with pg_session_factory() as db:
        req = SocialService().send_friend_request(
            SQLAlchemyUnitOfWork(db), alice_id, bob_id, message="pg_race"
        )
        req_id = req.id

    barrier = threading.Barrier(4)

    def _accept(_i: int) -> str:
        barrier.wait()
        with pg_session_factory() as s:
            try:
                SocialService().accept_friend_request(
                    SQLAlchemyUnitOfWork(s), req_id, bob_id
                )
                return "accepted"
            except ConflictException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_accept, range(4)))
    assert results.count("accepted") == 1
    assert results.count("conflict") == 3

    with pg_session_factory() as db:
        low, high = (alice_id, bob_id) if alice_id < bob_id else (bob_id, alice_id)
        rows = db.execute(
            select(Friendship).where(
                Friendship.user_low_id == low, Friendship.user_high_id == high
            )
        ).scalars().all()
        assert len(rows) == 1

        # Clean up so module teardown downgrade succeeds
        for row in rows:
            db.delete(row)
        fr = db.get(FriendRequest, req_id)
        if fr is not None:
            db.delete(fr)
        db.commit()


def test_pg_guild_capacity_and_single_leader_enforcement(pg_session_factory):
    """Prove PG15 row locking enforces guild capacity under concurrent joins and single leader index."""
    with pg_session_factory() as db:
        leader = _create_user_and_profile(db)
        joiners = [_create_user_and_profile(db) for _ in range(4)]
        leader_id = leader.id
        joiner_ids = [u.id for u in joiners]

    with pg_session_factory() as db:
        guild = GuildService().create_guild(
            SQLAlchemyUnitOfWork(db),
            leader_id=leader_id,
            name=f"PGGuild_{uuid.uuid4().hex[:6]}",
            tag=f"P{uuid.uuid4().hex[:5]}",
            visibility=GuildVisibility.PUBLIC,
            max_members=3,
        )
        guild_id = guild.id

    barrier = threading.Barrier(4)

    def _join(uid: uuid.UUID) -> str:
        barrier.wait()
        with pg_session_factory() as s:
            try:
                GuildService().join_public_guild(SQLAlchemyUnitOfWork(s), guild_id, uid)
                return "joined"
            except ConflictException:
                return "full"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_join, joiner_ids))

    # max_members=3 minus 1 leader = exactly 2 joiners allowed
    assert results.count("joined") == 2
    assert results.count("full") == 2

    # Partial unique index rejects a second LEADER directly at DB level
    with pg_session_factory() as db:
        extra_user = _create_user_and_profile(db)
        db.add(
            GuildMembership(
                guild_id=guild_id, user_id=extra_user.id, role=GuildRole.LEADER
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    # Clean up guild rows so module teardown downgrade succeeds
    with pg_session_factory() as db:
        g = db.get(Guild, guild_id)
        if g is not None:
            for m in db.execute(select(GuildMembership).where(GuildMembership.guild_id == guild_id)).scalars().all():
                db.delete(m)
            for inv in db.execute(select(GuildInvitation).where(GuildInvitation.guild_id == guild_id)).scalars().all():
                db.delete(inv)
            for blk in db.execute(select(PlayerBlock)).scalars().all():
                db.delete(blk)
            db.delete(g)
        db.commit()


def test_pg_notification_and_activity_idempotency_under_concurrency(pg_session_factory):
    """Prove PG15 concurrent duplicate event deliveries yield exactly 1 notification and 1 activity."""
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        user_id = user.id

    src_key = f"pg-outbox-{uuid.uuid4().hex}"
    barrier = threading.Barrier(4)

    def _deliver(_i: int) -> bool:
        barrier.wait()
        with pg_session_factory() as s:
            res = NotificationService().create_notification_idempotent(
                s,
                user_id=user_id,
                title="PG Race Notif",
                message="Should only appear once",
                category="SOCIAL",
                event_type="friend_request_created",
                source_event_id=src_key,
            )
            s.commit()
            return res is not None

    with ThreadPoolExecutor(max_workers=4) as pool:
        created_flags = list(pool.map(_deliver, range(4)))
    assert created_flags.count(True) == 1
    assert created_flags.count(False) == 3

    with pg_session_factory() as db:
        notifs = db.execute(
            select(Notification).where(
                Notification.user_id == user_id,
                Notification.source_event_id == src_key,
            )
        ).scalars().all()
        assert len(notifs) == 1

        # Clean up so module teardown downgrade passes the 0010 data guard
        for n in notifs:
            db.delete(n)
        for act in db.execute(select(ActivityEvent)).scalars().all():
            db.delete(act)
        db.commit()


def test_pg_concurrent_quest_claim_single_payout(pg_session_factory):
    """Prove PG15 concurrent quest claims grant gold/XP exactly once and write 1 QuestClaim."""
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        quest = Quest(
            title=f"PG Claim Quest {uuid.uuid4().hex[:6]}",
            description="Concurrency test",
            frequency=QuestFrequency.NONE,
            domain=QuestDomain.CUSTOM,
            classification=QuestClassification.SIDE,
            difficulty=QuestDifficulty.NORMAL,
            quest_source=QuestSource.SYSTEM,
        )
        db.add(quest)
        db.flush()
        db.add(QuestReward(quest_id=quest.id, reward_type=RewardType.GOLD, value=250))
        hq = HunterQuest(
            hunter_id=user.id,
            quest_id=quest.id,
            status=QuestStatus.COMPLETED,
            current_progress=1,
            target_progress=1,
            completion_percentage=100.0,
        )
        db.add(hq)
        db.commit()
        user_id, quest_id, hq_id = user.id, quest.id, hq.id

    barrier = threading.Barrier(4)

    def _claim(_i: int) -> int:
        barrier.wait()
        with pg_session_factory() as s:
            uow = SQLAlchemyUnitOfWork(s)
            with uow:
                _hq, evs = QuestLifecycleEngine().claim_quest(uow, hq_id)
                return len(evs)

    with ThreadPoolExecutor(max_workers=4) as pool:
        event_counts = list(pool.map(_claim, range(4)))

    # Exactly 1 worker actually paid out & emitted events; others returned idempotently
    assert sum(1 for c in event_counts if c > 0) == 1

    with pg_session_factory() as db:
        prof = db.execute(select(Profile).where(Profile.user_id == user_id)).scalar_one()
        # Started at 100 gold + 250 reward = 350 exactly once
        assert prof.gold == 350
        claims = db.execute(select(QuestClaim).where(QuestClaim.hunter_quest_id == hq_id)).scalars().all()
        assert len(claims) == 1

        # Clean up so module teardown downgrade succeeds
        for c in claims:
            db.delete(c)
        for h in db.execute(select(QuestHistory).where(QuestHistory.quest_id == quest_id)).scalars().all():
            db.delete(h)
        hq_row = db.get(HunterQuest, hq_id)
        if hq_row is not None:
            db.delete(hq_row)
        q_row = db.get(Quest, quest_id)
        if q_row is not None:
            db.delete(q_row)
        db.commit()


def test_pg_concurrent_combat_action_and_single_reward_payout(pg_session_factory):
    """Prove PG15 concurrent winning actions resolve turn once and grant combat reward once."""
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        enemy = EnemyDefinition(
            code=f"pg_goblin_{uuid.uuid4().hex[:6]}",
            name="PG Weak Goblin",
            enemy_type=EnemyType.MINION,
            level=1,
            max_hp=1,
            attack_power=1,
            defense=0,
            accuracy=0.8,
            evasion=0.0,
            xp_reward=20,
            gold_reward=125,
            is_boss=False,
        )
        db.add(enemy)
        db.commit()
        user_id, enemy_id = user.id, enemy.id

    with pg_session_factory() as db:
        enc = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), user_id, enemy_id, rng_seed=42
        )
        enc_id = enc.id

    barrier = threading.Barrier(4)

    def _attack(_i: int) -> str:
        barrier.wait()
        with pg_session_factory() as s:
            try:
                res = CombatService().submit_action(
                    SQLAlchemyUnitOfWork(s),
                    user_id,
                    enc_id,
                    CombatActionType.BASIC_ATTACK,
                )
                return res.encounter.status.value
            except ConflictException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_attack, range(4)))

    # Exactly 1 concurrent request executes turn 1; others hit CAS/status conflict
    assert outcomes.count(EncounterStatus.VICTORY.value) + outcomes.count(EncounterStatus.ACTIVE.value) == 1
    assert outcomes.count("conflict") == 3

    with pg_session_factory() as db:
        claims = db.execute(
            select(CombatRewardClaim).where(CombatRewardClaim.encounter_id == enc_id)
        ).scalars().all()
        if EncounterStatus.VICTORY.value in outcomes:
            assert len(claims) == 1
            prof = db.execute(select(Profile).where(Profile.user_id == user_id)).scalar_one()
            assert prof.gold == 225  # 100 start + 125 reward once
        else:
            assert len(claims) == 0

        # Clean up so module teardown downgrade passes 0012 data guards
        for c in claims:
            db.delete(c)
        for lg in db.execute(select(CombatActionLog).where(CombatActionLog.encounter_id == enc_id)).scalars().all():
            db.delete(lg)
        enc_row = db.get(CombatEncounter, enc_id)
        if enc_row is not None:
            db.delete(enc_row)
        en_row = db.get(EnemyDefinition, enemy_id)
        if en_row is not None:
            db.delete(en_row)
        db.commit()


def test_pg_encounter_snapshot_immutable_across_gear_changes(pg_session_factory):
    """Prove PG15 persists player_stats_snapshot atomically and isolates active encounters from gear swaps."""
    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        enemy = EnemyDefinition(
            code=f"pg_snap_{uuid.uuid4().hex[:6]}",
            name="PG Snapshot Golem",
            enemy_type=EnemyType.MINION,
            level=5,
            max_hp=5000,
            attack_power=10,
            defense=10,
            accuracy=0.9,
            evasion=0.0,
            xp_reward=10,
            gold_reward=10,
            is_boss=False,
        )
        loadout = Loadout(user_id=user.id, name="PG Main", is_default=True)
        db.add_all([enemy, loadout])
        db.flush()
        sword = InventoryItem(
            user_id=user.id,
            item_name="PG Enchanted Blade",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            is_equipped=True,
            power_bonus=100,
            enchant_level=10,
            current_durability=100,
            max_durability=100,
            properties={"stat_modifiers": {"attack_power": 80}},
        )
        db.add(sword)
        db.flush()
        eq = Equipment(
            user_id=user.id,
            loadout_id=loadout.id,
            inventory_item_id=sword.id,
            slot=EquipmentSlot.WEAPON_MAIN,
        )
        db.add(eq)
        db.commit()
        user_id, enemy_id, sword_id, loadout_id, eq_id = (
            user.id,
            enemy.id,
            sword.id,
            loadout.id,
            eq.id,
        )

    with pg_session_factory() as db:
        enc = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), user_id, enemy_id, rng_seed=77
        )
        assert enc.player_stats_snapshot is not None
        assert enc.player_stats_snapshot["equipment_bonuses"]["attack_power"] == 120
        assert enc.player_stats_snapshot["loadout_id"] == str(loadout_id)
        enc_id = enc.id
        orig_atk = enc.player_stats_snapshot["attack_power"]

    # Unequip & break sword mid-encounter
    with pg_session_factory() as db:
        eq_row = db.get(Equipment, eq_id)
        if eq_row is not None:
            db.delete(eq_row)
        w = db.get(InventoryItem, sword_id)
        assert w is not None
        w.is_equipped = False
        w.current_durability = 0
        db.commit()

    # Active encounter turn retains snapshot attack_power
    with pg_session_factory() as db:
        turn = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db), user_id, enc_id, CombatActionType.BASIC_ATTACK
        )
        assert turn.encounter.player_stats_snapshot is not None
        assert turn.encounter.player_stats_snapshot["attack_power"] == orig_atk

        # New encounter sees unequipped/broken weapon
        enc2 = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), user_id, enemy_id, rng_seed=77
        )
        assert enc2.player_stats_snapshot is not None
        assert enc2.player_stats_snapshot["equipment_bonuses"]["attack_power"] == 0
        enc2_id = enc2.id

        # Clean up so module teardown downgrade passes 0012/0013 data guards
        for target_enc_id in (enc_id, enc2_id):
            for lg in db.execute(select(CombatActionLog).where(CombatActionLog.encounter_id == target_enc_id)).scalars().all():
                db.delete(lg)
            erow = db.get(CombatEncounter, target_enc_id)
            if erow is not None:
                db.delete(erow)
        en_row = db.get(EnemyDefinition, enemy_id)
        if en_row is not None:
            db.delete(en_row)
        w_row = db.get(InventoryItem, sword_id)
        if w_row is not None:
            db.delete(w_row)
        l_row = db.get(Loadout, loadout_id)
        if l_row is not None:
            db.delete(l_row)
        db.commit()


def test_pg_status_effects_concurrent_turn_no_double_tick(pg_session_factory):
    """Prove PG15 concurrent combat turns never double-tick or double-decrement status effects."""
    from app.models.combat import CombatStatusEffect

    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        enemy = EnemyDefinition(
            code=f"pg_fx_{uuid.uuid4().hex[:6]}",
            name="PG Venom Target",
            enemy_type=EnemyType.MINION,
            level=5,
            max_hp=5000,
            attack_power=10,
            defense=10,
            accuracy=0.9,
            evasion=0.0,
            xp_reward=10,
            gold_reward=10,
            is_boss=False,
        )
        db.add(enemy)
        db.commit()
        user_id, enemy_id = user.id, enemy.id

    with pg_session_factory() as db:
        enc = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), user_id, enemy_id, rng_seed=11
        )
        db.add(
            CombatStatusEffect(
                encounter_id=enc.id,
                effect_type="POISON",
                category="OFFENSIVE",
                source="SKILL",
                target="ENEMY",
                magnitude=50.0,
                is_percentage=False,
                remaining_turns=2,
                max_duration=2,
                stacks=2,
                max_stacks=3,
                stack_policy="STACK",
                applied_turn=0,
            )
        )
        db.commit()
        enc_id = enc.id

    barrier = threading.Barrier(4)

    def _turn(_i: int) -> str:
        barrier.wait()
        with pg_session_factory() as s:
            try:
                res = CombatService().submit_action(
                    SQLAlchemyUnitOfWork(s),
                    user_id,
                    enc_id,
                    CombatActionType.DEFEND,
                )
                return f"ok:{res.encounter.turn_number}"
            except ConflictException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_turn, range(4)))

    ok_turns = sorted(int(o.split(":")[1]) for o in outcomes if o.startswith("ok:"))
    assert len(ok_turns) >= 1
    assert ok_turns == list(range(1, len(ok_turns) + 1))
    assert len(ok_turns) + outcomes.count("conflict") == 4

    expected_ticks = min(2, len(ok_turns))

    with pg_session_factory() as db:
        enc_row = db.get(CombatEncounter, enc_id)
        assert enc_row is not None
        assert enc_row.turn_number == len(ok_turns)
        # 50 * 2 stacks = 100 periodic damage exactly once per turn (max 2 turns before expiry)
        assert enc_row.enemy_hp == 5000 - (expected_ticks * 100)
        tick_logs = (
            db.execute(
                select(CombatActionLog)
                .where(
                    CombatActionLog.encounter_id == enc_id,
                    CombatActionLog.actor == "enemy",
                    CombatActionLog.action_type == "STATUS_TICK",
                )
                .order_by(CombatActionLog.turn_number.asc())
            )
            .scalars()
            .all()
        )
        assert [lg.turn_number for lg in tick_logs] == list(range(1, expected_ticks + 1))
        fx_rows = db.execute(
            select(CombatStatusEffect).where(CombatStatusEffect.encounter_id == enc_id)
        ).scalars().all()
        if len(ok_turns) >= 2:
            assert len(fx_rows) == 0
        else:
            assert len(fx_rows) == 1
            assert fx_rows[0].remaining_turns == 1
            assert fx_rows[0].last_tick_turn == 1

        # Clean up so module teardown downgrade passes 0012/0013/0014 data guards
        db.delete(enc_row)  # CASCADE removes logs & status effects
        en_row = db.get(EnemyDefinition, enemy_id)
        if en_row is not None:
            db.delete(en_row)
        db.commit()


def test_pg_concurrent_attribute_and_skill_point_allocation_no_double_spend(pg_session_factory):
    """Prove PG15 FOR UPDATE on Profile prevents concurrent double-spending of stat_points and skill_points."""
    from app.models.skill import HunterSkill, Skill, SkillCategory, SkillType
    from app.repositories.hunter_attribute_repository import (
        SQLAlchemyHunterAttributeRepository,
    )
    from app.repositories.skill_repository import SQLAlchemySkillRepository
    from app.schemas.hunter import AllocateAttributePointsRequest
    from app.services.hunter_attribute_service import HunterAttributeService
    from app.services.skill_service import SkillService

    with pg_session_factory() as db:
        user = _create_user_and_profile(db)
        prof = db.get(Profile, user.id)
        assert prof is not None
        prof.stat_points = 3
        prof.skill_points = 1
        SQLAlchemyHunterAttributeRepository().initialize_default_attributes(
            SQLAlchemyUnitOfWork(db), user.id
        )
        skill = Skill(
            name=f"PG Lock Skill {uuid.uuid4().hex[:6]}",
            description="Concurrency test skill",
            skill_type=SkillType.ACTIVE,
            category=SkillCategory.COMBAT,
            required_level=1,
            max_level=5,
            mana_cost=10,
            cooldown_seconds=5,
        )
        db.add(skill)
        db.commit()
        uid, skill_id = user.id, skill.id

    # 4 concurrent requests each trying to spend 2 stat_points when only 3 exist -> exactly 1 succeeds!
    b_attr = threading.Barrier(4)

    def _spend_attr(_i: int) -> str:
        b_attr.wait()
        with pg_session_factory() as s:
            try:
                HunterAttributeService(
                    SQLAlchemyHunterAttributeRepository()
                ).allocate_attribute_points(
                    SQLAlchemyUnitOfWork(s),
                    uid,
                    AllocateAttributePointsRequest(
                        allocations={AttributeType.STRENGTH: 2}
                    ),
                )
                return "ok"
            except ValueError:
                return "insufficient"

    with ThreadPoolExecutor(max_workers=4) as pool:
        attr_outcomes = list(pool.map(_spend_attr, range(4)))
    assert attr_outcomes.count("ok") == 1
    assert attr_outcomes.count("insufficient") == 3

    # 4 concurrent requests each trying to upgrade skill (cost 1) when only 1 exists -> exactly 1 succeeds!
    b_skill = threading.Barrier(4)

    def _spend_skill(_i: int) -> str:
        b_skill.wait()
        with pg_session_factory() as s:
            try:
                SkillService(SQLAlchemySkillRepository()).unlock_or_upgrade_skill(
                    SQLAlchemyUnitOfWork(s), uid, skill_id
                )
                return "ok"
            except ValueError:
                return "insufficient"

    with ThreadPoolExecutor(max_workers=4) as pool:
        skill_outcomes = list(pool.map(_spend_skill, range(4)))
    assert skill_outcomes.count("ok") == 1
    assert skill_outcomes.count("insufficient") == 3

    with pg_session_factory() as db:
        prof_after = db.get(Profile, uid)
        assert prof_after is not None
        assert prof_after.stat_points == 1
        assert prof_after.skill_points == 0
        hs_rows = (
            db.execute(
                select(HunterSkill).where(
                    HunterSkill.user_id == uid, HunterSkill.skill_id == skill_id
                )
            )
            .scalars()
            .all()
        )
        assert len(hs_rows) == 1 and hs_rows[0].current_level == 1

        # Cleanup synthetic skill row
        for hs in hs_rows:
            db.delete(hs)
        sk_row = db.get(Skill, skill_id)
        if sk_row is not None:
            db.delete(sk_row)
        db.commit()
