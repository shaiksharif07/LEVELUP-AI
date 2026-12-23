"""Comprehensive tests for Sprint 7 Module 6: Advanced Quest & Mission Engine."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from alembic import command
from app.api.deps import get_db
from app.core.database import Base
from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.core.events.subscribers.quest_subscriber import register_quest_subscriber
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.quest_generation_engine import QuestGenerationEngine
from app.engines.quest_lifecycle_engine import (
    QuestDomainException,
    QuestExpired,
    QuestLifecycleEngine,
)
from app.engines.reward_engine import RewardEngine
from app.main import app
from app.models.economy import GoldLedgerEntry
from app.models.quest import (
    HunterQuest,
    ObjectiveType,
    Quest,
    QuestClaim,
    QuestClassification,
    QuestCondition,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestHistory,
    QuestReward,
    QuestSource,
    QuestStatus,
    RewardType,
)
from app.models.user import InventoryItem, Profile, User, UserRole
from app.repositories.hunter_quest_repository import SQLAlchemyHunterQuestRepository
from app.repositories.quest_template_repository import SQLAlchemyQuestTemplateRepository
from app.services.quest_command_service import QuestCommandService


def _make_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_fk(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    return engine


@pytest.fixture()
def quest_env():
    engine = _make_engine()
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    reset_rate_limits()
    register_quest_subscriber()

    def _override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield client, factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _create_hunter(db, username: str, level: int = 5, gold: int = 100) -> User:
    u = User(
        username=username,
        email=f"{username}@levelup.ai",
        hashed_password="h",
        is_active=True,
        role=UserRole.PLAYER,
    )
    db.add(u)
    db.flush()
    db.add(Profile(user_id=u.id, level=level, power_score=level * 100, gold=gold))
    db.commit()
    db.refresh(u)
    return u


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user.id), user.role.value)}"}


def _make_quest(
    db,
    title: str,
    *,
    prerequisite_quest_id=None,
    is_repeatable: bool = False,
    repeat_cooldown_hours: int | None = None,
    duration_hours: int | None = None,
    min_level: int = 1,
    gold: int = 200,
    xp: int = 50,
    item_name: str | None = None,
    objectives: list[tuple[ObjectiveType, int, str | None]] | None = None,
) -> Quest:
    q = Quest(
        title=title,
        description=f"Desc {title}",
        frequency=QuestFrequency.NONE,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.NORMAL,
        quest_source=QuestSource.SYSTEM,
        prerequisite_quest_id=prerequisite_quest_id,
        is_repeatable=is_repeatable,
        repeat_cooldown_hours=repeat_cooldown_hours,
        duration_hours=duration_hours,
        min_level=min_level,
    )
    db.add(q)
    db.flush()
    if gold:
        db.add(QuestReward(quest_id=q.id, reward_type=RewardType.GOLD, value=gold))
    if xp:
        db.add(QuestReward(quest_id=q.id, reward_type=RewardType.XP, value=xp))
    if item_name:
        db.add(
            QuestReward(
                quest_id=q.id,
                reward_type=RewardType.ITEM,
                value=1,
                metadata_json={"item_name": item_name, "item_type": "consumable"},
            )
        )
    if objectives:
        for obj_type, target, key in objectives:
            db.add(
                QuestCondition(
                    quest_id=q.id,
                    condition_type="rpg_objective",
                    objective_type=obj_type.value,
                    metric=obj_type.value,
                    operator=">=",
                    target_value=target,
                    unit="count",
                    metadata_json={"target_key": key} if key else None,
                )
            )
    db.commit()
    db.refresh(q)
    return q


def test_multi_objective_event_progression_dedup_and_atomic_claim(quest_env):
    client, factory = quest_env
    with factory() as db:
        hunter = _create_hunter(db, "q_hero", level=5, gold=100)
        q = _make_quest(
            db,
            "Shadow Gate Trial",
            gold=250,
            xp=40,
            item_name="Mana Elixir",
            objectives=[
                (ObjectiveType.COMPLETE_DUNGEON, 2, None),
                (ObjectiveType.GUILD_ACTIVITY, 1, None),
            ],
        )
        hq = HunterQuest(
            hunter_id=hunter.id,
            quest_id=q.id,
            status=QuestStatus.AVAILABLE,
            current_progress=0,
            target_progress=3,
            completion_percentage=0.0,
        )
        db.add(hq)
        db.commit()
        hunter_id, hq_id = hunter.id, hq.id

    # Accept initializes HunterQuestObjective rows
    acc = client.post(f"/api/v1/quests/{hq_id}/accept", headers=_auth(hunter))
    assert acc.status_code == 200

    # Check GET /api/v1/quests/active & /progress
    active_res = client.get("/api/v1/quests/active", headers=_auth(hunter))
    assert active_res.status_code == 200
    assert len(active_res.json()["data"]["items"]) == 1
    assert len(active_res.json()["data"]["items"][0]["objectives"]) == 2

    prog_res = client.get("/api/v1/quests/progress", headers=_auth(hunter))
    assert prog_res.status_code == 200
    assert len(prog_res.json()["data"]) == 1

    # Cannot claim incomplete quest
    assert client.post(f"/api/v1/quests/{hq_id}/claim", headers=_auth(hunter)).status_code == 409

    # Emit duplicate DUNGEON_RAID_COMPLETED with SAME outbox_event_id -> advances ONLY by 1!
    with factory() as db:
        for _ in range(3):
            event_bus.publish(
                db,
                DomainEvent(
                    event_type=EventType.DUNGEON_RAID_COMPLETED,
                    user_id=hunter_id,
                    source="test",
                    data={"outbox_event_id": "evt-dungeon-1"},
                ),
            )
        db.commit()

    prog_mid = client.get("/api/v1/quests/progress", headers=_auth(hunter)).json()["data"][0]
    assert prog_mid["current_progress"] == 1
    assert prog_mid["status"] == QuestStatus.IN_PROGRESS.value

    # Complete second dungeon + guild activity -> auto-transitions to COMPLETED!
    with factory() as db:
        event_bus.publish(
            db,
            DomainEvent(
                event_type=EventType.DUNGEON_RAID_COMPLETED,
                user_id=hunter_id,
                source="test",
                data={"outbox_event_id": "evt-dungeon-2"},
            ),
        )
        event_bus.publish(
            db,
            DomainEvent(
                event_type=EventType.GUILD_CREATED,
                user_id=hunter_id,
                source="test",
                data={"outbox_event_id": "evt-guild-1"},
            ),
        )
        db.commit()

    prog_done = client.get("/api/v1/quests/progress", headers=_auth(hunter)).json()["data"][0]
    assert prog_done["status"] == QuestStatus.COMPLETED.value
    assert prog_done["completion_percentage"] == 100.0

    # Claim atomically pays gold (via EconomyService ledger), XP, and item ONCE
    claim1 = client.post(f"/api/v1/quests/{hq_id}/claim", headers=_auth(hunter))
    assert claim1.status_code == 200
    assert claim1.json()["data"]["quest"]["status"] == QuestStatus.REWARDED.value

    # Second claim is idempotent (zero double payout!)
    claim2 = client.post(f"/api/v1/quests/{hq_id}/claim", headers=_auth(hunter))
    assert claim2.status_code == 200

    with factory() as db:
        prof = db.execute(select(Profile).where(Profile.user_id == hunter_id)).scalar_one()
        assert prof.gold == 350  # 100 + 250 once
        assert len(db.execute(select(GoldLedgerEntry)).scalars().all()) == 1
        assert len(db.execute(select(QuestClaim)).scalars().all()) == 1
        assert len(db.execute(select(QuestHistory)).scalars().all()) == 1
        items = db.execute(select(InventoryItem).where(InventoryItem.user_id == hunter_id)).scalars().all()
        assert len(items) == 1 and items[0].item_name == "Mana Elixir" and items[0].quantity == 1


def test_quest_prerequisites_chain_repeatable_and_expiration(quest_env):
    _client, factory = quest_env
    with factory() as db:
        hunter = _create_hunter(db, "q_chain", level=3, gold=0)
        q1 = _make_quest(
            db,
            "Chain Part 1",
            gold=50,
            xp=0,
            is_repeatable=True,
            repeat_cooldown_hours=1,
            duration_hours=24,
        )
        q2 = _make_quest(
            db,
            "Chain Part 2",
            prerequisite_quest_id=q1.id,
            min_level=5,
            gold=100,
            xp=0,
        )
        hq1 = HunterQuest(
            hunter_id=hunter.id,
            quest_id=q1.id,
            status=QuestStatus.AVAILABLE,
            current_progress=0,
            target_progress=1,
            completion_percentage=0.0,
        )
        hq2 = HunterQuest(
            hunter_id=hunter.id,
            quest_id=q2.id,
            status=QuestStatus.AVAILABLE,
            current_progress=0,
            target_progress=1,
            completion_percentage=0.0,
        )
        db.add_all([hq1, hq2])
        db.commit()
        hunter_id, hq1_id, hq2_id = hunter.id, hq1.id, hq2.id

    engine = QuestLifecycleEngine()
    cmd = QuestCommandService(
        hunter_quest_repository=SQLAlchemyHunterQuestRepository(),
        quest_template_repository=SQLAlchemyQuestTemplateRepository(),
        generation_engine=QuestGenerationEngine(),
        lifecycle_engine=engine,
        reward_engine=RewardEngine(),
    )

    # q2 blocked by min_level and prerequisite
    with factory() as db:
        with pytest.raises(QuestDomainException, match="Level 5"):
            engine.accept_quest(SQLAlchemyUnitOfWork(db), hq2_id)

    with factory() as db:
        prof = db.get(Profile, hunter_id)
        assert prof is not None
        prof.level = 5
        db.commit()
        with pytest.raises(QuestDomainException, match="Prerequisite"):
            engine.accept_quest(SQLAlchemyUnitOfWork(db), hq2_id)

    # Accept, complete, claim q1
    with factory() as db:
        with SQLAlchemyUnitOfWork(db) as uow:
            engine.accept_quest(uow, hq1_id)
    with factory() as db:
        with SQLAlchemyUnitOfWork(db) as uow:
            engine.update_progress(uow, hq1_id, 1)
    with factory() as db:
        cmd.claim_quest(SQLAlchemyUnitOfWork(db), hunter_id, hq1_id)

    # Now q2 prerequisite is satisfied!
    with factory() as db:
        with SQLAlchemyUnitOfWork(db) as uow:
            hq2_acc, _ = engine.accept_quest(uow, hq2_id)
            assert hq2_acc.status == QuestStatus.ACCEPTED

    # Repeatable q1 blocked while on cooldown, allowed once cooldown elapsed
    with factory() as db:
        with pytest.raises(QuestDomainException, match="cooldown"):
            cmd.repeat_quest(SQLAlchemyUnitOfWork(db), hunter_id, hq1_id)
    with factory() as db:
        hq1_row = db.get(HunterQuest, hq1_id)
        assert hq1_row is not None
        hq1_row.claimed_at = datetime.now(timezone.utc) - timedelta(hours=2)
        db.commit()
    with factory() as db:
        new_hq = cmd.repeat_quest(SQLAlchemyUnitOfWork(db), hunter_id, hq1_id)
        assert new_hq.repeat_count == 1
        assert new_hq.status == QuestStatus.ACCEPTED
        new_hq_id = new_hq.id

    # Expiring a quest sets EXPIRED and blocks claiming
    with factory() as db:
        row = db.get(HunterQuest, new_hq_id)
        assert row is not None
        row.status = QuestStatus.COMPLETED
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    with factory() as db:
        with pytest.raises(QuestExpired):
            cmd.claim_quest(SQLAlchemyUnitOfWork(db), hunter_id, new_hq_id)
    with factory() as db:
        assert db.get(HunterQuest, new_hq_id).status == QuestStatus.EXPIRED  # type: ignore[union-attr]

    # Batch expire_due_quests idempotent & doesn't emit for non-expired quests
    with factory() as db:
        assert engine.expire_due_quests(SQLAlchemyUnitOfWork(db)) == 0


def test_concurrent_quest_claim_single_payout_sqlite_file(tmp_path: Path):
    db_file = tmp_path / "quest_conc.db"
    eng = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False)
    try:
        with factory() as db:
            u = _create_hunter(db, "q_conc", level=5, gold=100)
            q = _make_quest(db, "Conc Quest", gold=300, xp=0)
            hq = HunterQuest(
                hunter_id=u.id,
                quest_id=q.id,
                status=QuestStatus.COMPLETED,
                current_progress=1,
                target_progress=1,
                completion_percentage=100.0,
            )
            db.add(hq)
            db.commit()
            u_id, hq_id = u.id, hq.id

        def _claim(_i: int) -> int:
            with factory() as s:
                uow = SQLAlchemyUnitOfWork(s)
                with uow:
                    _, evs = QuestLifecycleEngine().claim_quest(uow, hq_id)
                    return len(evs)

        with ThreadPoolExecutor(max_workers=4) as pool:
            counts = list(pool.map(_claim, range(4)))
        assert sum(1 for c in counts if c > 0) == 1
        with factory() as db:
            assert db.execute(select(Profile).where(Profile.user_id == u_id)).scalar_one().gold == 400
            assert len(db.execute(select(QuestClaim)).scalars().all()) == 1
            assert len(db.execute(select(GoldLedgerEntry)).scalars().all()) == 1
    finally:
        eng.dispose()


def test_sqlite_migration_0011_upgrade_and_safe_downgrade_guard(tmp_path: Path):
    db_file = tmp_path / "mig0011.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0010_notifications_and_activity")
    command.upgrade(cfg, "0011_advanced_quest_engine")
    # Clean downgrade on empty new tables
    command.downgrade(cfg, "0010_notifications_and_activity")
    command.upgrade(cfg, "0011_advanced_quest_engine")

    eng = create_engine(db_url)
    factory = sessionmaker(bind=eng)
    try:
        with factory() as db:
            u = _create_hunter(db, "m11_u", gold=0)
            q = _make_quest(db, "Mig11 Quest", gold=10, xp=0)
            hq = HunterQuest(
                hunter_id=u.id,
                quest_id=q.id,
                status=QuestStatus.COMPLETED,
                current_progress=1,
                target_progress=1,
                completion_percentage=100.0,
            )
            db.add(hq)
            db.commit()
            with SQLAlchemyUnitOfWork(db) as uow:
                QuestLifecycleEngine().claim_quest(uow, hq.id)

        with pytest.raises(RuntimeError, match="Cannot safely downgrade 0011_advanced_quest_engine"):
            command.downgrade(cfg, "0010_notifications_and_activity")
    finally:
        eng.dispose()
