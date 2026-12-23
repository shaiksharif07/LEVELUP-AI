"""Comprehensive tests for Sprint 8 Module 1: Combat & Enemy Encounter Engine."""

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
from app.core.events.subscribers.quest_subscriber import register_quest_subscriber
from app.core.exceptions import ConflictException
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.main import app
from app.models.combat import (
    CombatActionType,
    CombatEncounter,
    CombatRewardClaim,
    EncounterStatus,
    EnemyDefinition,
    EnemyType,
)
from app.models.economy import GoldLedgerEntry
from app.models.quest import (
    HunterQuest,
    HunterQuestObjective,
    ObjectiveType,
    Quest,
    QuestClassification,
    QuestCondition,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestSource,
    QuestStatus,
)
from app.models.skill import HunterSkill, Skill, SkillCategory, SkillType
from app.models.user import InventoryItem, Profile, User, UserRole
from app.services.combat_service import CombatService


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
def combat_env():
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


def _create_user(db, username: str, *, role: UserRole = UserRole.PLAYER, level: int = 10, gold: int = 100) -> User:
    u = User(
        username=username,
        email=f"{username}@levelup.ai",
        hashed_password="h",
        is_active=True,
        role=role,
    )
    db.add(u)
    db.flush()
    db.add(Profile(user_id=u.id, level=level, power_score=level * 100, gold=gold))
    db.commit()
    db.refresh(u)
    return u


def _auth(u: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(u.id), u.role.value)}"}


def test_enemy_admin_auth_combat_victory_rewards_and_quest_integration(combat_env):
    client, factory = combat_env
    with factory() as db:
        admin = _create_user(db, "c_admin", role=UserRole.ADMIN)
        hero = _create_user(db, "c_hero", level=15, gold=100)
        other = _create_user(db, "c_other", level=5, gold=0)
        hero_id = hero.id

        # Give hero an active KILL_ENEMY quest targeting "goblin_scout"
        q = Quest(
            title="Slay Goblin Scout",
            description="Defeat a goblin scout in combat.",
            frequency=QuestFrequency.NONE,
            domain=QuestDomain.CUSTOM,
            classification=QuestClassification.SIDE,
            difficulty=QuestDifficulty.EASY,
            quest_source=QuestSource.SYSTEM,
        )
        db.add(q)
        db.flush()
        cond = QuestCondition(
            quest_id=q.id,
            condition_type="rpg_objective",
            objective_type=ObjectiveType.KILL_ENEMY.value,
            metric="kill_enemy",
            operator=">=",
            target_value=1,
            unit="kills",
            metadata_json={"target_key": "goblin_scout"},
        )
        db.add(cond)
        db.flush()
        hq = HunterQuest(
            hunter_id=hero.id,
            quest_id=q.id,
            status=QuestStatus.ACCEPTED,
            current_progress=0,
            target_progress=1,
            completion_percentage=0.0,
        )
        db.add(hq)
        db.flush()
        db.add(
            HunterQuestObjective(
                hunter_quest_id=hq.id,
                condition_id=cond.id,
                objective_type=ObjectiveType.KILL_ENEMY.value,
                target_key="goblin_scout",
                current_value=0,
                target_value=1,
                is_completed=False,
            )
        )
        db.commit()
        hq_id = hq.id
        admin_hdr = _auth(admin)
        hero_hdr = _auth(hero)
        other_hdr = _auth(other)

    # Ordinary player cannot create enemy definitions (ADMIN only)
    enemy_payload = {
        "code": "goblin_scout",
        "name": "Goblin Scout",
        "enemy_type": "MINION",
        "level": 1,
        "max_hp": 10,
        "attack_power": 5,
        "defense": 0,
        "evasion": 0.0,
        "xp_reward": 30,
        "gold_reward": 150,
        "drop_table": [
            {"item_name": "Goblin Ear", "item_type": "consumable", "rarity": "Common", "quantity": 1, "chance": 1.0}
        ],
    }
    assert client.post("/api/v1/combat/enemies", json=enemy_payload, headers=hero_hdr).status_code == 403
    en_res = client.post("/api/v1/combat/enemies", json=enemy_payload, headers=admin_hdr)
    assert en_res.status_code == 201
    enemy_id = en_res.json()["data"]["id"]

    # Duplicate enemy code rejected
    assert client.post("/api/v1/combat/enemies", json=enemy_payload, headers=admin_hdr).status_code == 409

    # Start encounter
    start_res = client.post(
        "/api/v1/combat/encounters",
        json={"enemy_id": enemy_id},
        headers=hero_hdr,
    )
    assert start_res.status_code == 201
    enc_id = start_res.json()["data"]["id"]

    # Another player cannot view or act on hero's encounter
    assert client.get(f"/api/v1/combat/encounters/{enc_id}", headers=other_hdr).status_code == 404
    assert (
        client.post(
            f"/api/v1/combat/encounters/{enc_id}/actions",
            json={"action_type": "BASIC_ATTACK"},
            headers=other_hdr,
        ).status_code
        == 403
    )

    # Fight until victory (with high hero level & 10 HP goblin, 1-2 turns)
    final_status = "ACTIVE"
    last_idem = None
    for i in range(10):
        last_idem = f"atk-{i}"
        act_res = client.post(
            f"/api/v1/combat/encounters/{enc_id}/actions",
            json={"action_type": "BASIC_ATTACK", "idempotency_key": last_idem},
            headers=hero_hdr,
        )
        assert act_res.status_code == 200
        final_status = act_res.json()["data"]["encounter"]["status"]
        if final_status == "VICTORY":
            break
    assert final_status == "VICTORY"

    # Replaying winning action with same idempotency_key returns cached result without double reward!
    replay = client.post(
        f"/api/v1/combat/encounters/{enc_id}/actions",
        json={"action_type": "BASIC_ATTACK", "idempotency_key": last_idem},
        headers=hero_hdr,
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["replayed"] is True

    # Verify gold ledger, item drop, reward claim, AND quest auto-completion!
    with factory() as db:
        prof = db.execute(select(Profile).where(Profile.user_id == hero_id)).scalar_one()
        assert prof.gold == 250  # 100 + 150 once
        assert len(db.execute(select(GoldLedgerEntry)).scalars().all()) == 1
        assert len(db.execute(select(CombatRewardClaim)).scalars().all()) == 1
        drops = db.execute(select(InventoryItem).where(InventoryItem.user_id == hero_id)).scalars().all()
        assert len(drops) == 1 and drops[0].item_name == "Goblin Ear"
        hq_after = db.get(HunterQuest, hq_id)
        assert hq_after is not None and hq_after.status == QuestStatus.COMPLETED


def test_boss_skill_cooldown_defeat_and_flee_flows(combat_env):
    client, factory = combat_env
    with factory() as db:
        hero = _create_user(db, "skill_hero", level=5, gold=0)
        skill = Skill(
            name="Shadow Slash",
            description="Burst strike",
            skill_type=SkillType.ACTIVE,
            category=SkillCategory.COMBAT,
            mana_cost=10,
            cooldown_seconds=30,
            required_level=1,
            max_level=5,
            scaling={"base_multiplier": 5.0, "per_level": 1.0},
        )
        db.add(skill)
        db.flush()
        db.add(HunterSkill(user_id=hero.id, skill_id=skill.id, current_level=1, is_equipped=True))
        boss = EnemyDefinition(
            code="igris_boss",
            name="Blood-Red Commander Igris",
            enemy_type=EnemyType.BOSS,
            level=20,
            max_hp=5000,
            attack_power=10000,
            defense=100,
            accuracy=0.99,
            evasion=0.0,
            xp_reward=500,
            gold_reward=500,
            is_boss=True,
        )
        weak_minion = EnemyDefinition(
            code="slime_flee",
            name="Slime",
            enemy_type=EnemyType.MINION,
            level=1,
            max_hp=100,
            attack_power=1,
            defense=0,
            xp_reward=5,
            gold_reward=5,
        )
        db.add_all([boss, weak_minion])
        db.commit()
        hero_id, skill_id, boss_id, slime_id = hero.id, skill.id, boss.id, weak_minion.id

    # Start boss fight -> cast Shadow Slash -> puts skill on cooldown & fight ends in DEFEAT
    enc_id = client.post(
        "/api/v1/combat/encounters", json={"enemy_id": str(boss_id)}, headers=_auth(hero)
    ).json()["data"]["id"]
    t1 = client.post(
        f"/api/v1/combat/encounters/{enc_id}/actions",
        json={"action_type": "SKILL", "skill_id": str(skill_id)},
        headers=_auth(hero),
    )
    assert t1.status_code == 200
    assert str(skill_id) in t1.json()["data"]["encounter"]["skill_cooldowns"]
    enc_status = t1.json()["data"]["encounter"]["status"]
    if enc_status == "ACTIVE":
        # Cooldown enforced on immediate re-cast
        assert (
            client.post(
                f"/api/v1/combat/encounters/{enc_id}/actions",
                json={"action_type": "SKILL", "skill_id": str(skill_id)},
                headers=_auth(hero),
            ).status_code
            == 409
        )
        for _ in range(10):
            nxt = client.post(
                f"/api/v1/combat/encounters/{enc_id}/actions",
                json={"action_type": "DEFEND"},
                headers=_auth(hero),
            )
            assert nxt.status_code == 200
            enc_status = nxt.json()["data"]["encounter"]["status"]
            if enc_status == "DEFEAT":
                break
    assert enc_status == "DEFEAT"

    # Flee flow cancels cleanly with no rewards
    slime_enc = client.post(
        "/api/v1/combat/encounters", json={"enemy_id": str(slime_id)}, headers=_auth(hero)
    ).json()["data"]["id"]
    flee_res = client.post(
        f"/api/v1/combat/encounters/{slime_enc}/actions",
        json={"action_type": "FLEE"},
        headers=_auth(hero),
    )
    assert flee_res.status_code == 200
    assert flee_res.json()["data"]["encounter"]["status"] == "CANCELLED"

    # Expired encounter refuses actions & persists EXPIRED
    with factory() as db:
        exp_enc = CombatService().start_encounter(SQLAlchemyUnitOfWork(db), hero_id, slime_id)
        exp_id = exp_enc.id
        row = db.get(CombatEncounter, exp_id)
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert (
        client.post(
            f"/api/v1/combat/encounters/{exp_id}/actions",
            json={"action_type": "BASIC_ATTACK"},
            headers=_auth(hero),
        ).status_code
        == 409
    )
    with factory() as db:
        assert db.get(CombatEncounter, exp_id).status == EncounterStatus.EXPIRED  # type: ignore[union-attr]


def test_concurrent_combat_action_only_one_turn_executes(tmp_path: Path):
    db_file = tmp_path / "combat_conc.db"
    eng = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False)
    try:
        with factory() as db:
            u = _create_user(db, "conc_fighter", level=20, gold=100)
            enemy = EnemyDefinition(
                code="conc_mob",
                name="Conc Mob",
                enemy_type=EnemyType.MINION,
                level=1,
                max_hp=1,
                attack_power=1,
                defense=0,
                evasion=0.0,
                xp_reward=10,
                gold_reward=50,
            )
            db.add(enemy)
            db.commit()
            u_id, e_id = u.id, enemy.id
        with factory() as db:
            enc = CombatService().start_encounter(
                SQLAlchemyUnitOfWork(db), u_id, e_id, rng_seed=123
            )
            enc_id = enc.id

        def _hit(_i: int) -> str:
            with factory() as s:
                try:
                    res = CombatService().submit_action(
                        SQLAlchemyUnitOfWork(s), u_id, enc_id, CombatActionType.BASIC_ATTACK
                    )
                    return res.encounter.status.value
                except ConflictException:
                    return "conflict"

        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(_hit, range(4)))
        assert res.count("conflict") == 3
    finally:
        eng.dispose()


def test_sqlite_migration_0012_upgrade_and_safe_downgrade_guard(tmp_path: Path):
    db_file = tmp_path / "mig0012.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0011_advanced_quest_engine")
    command.upgrade(cfg, "0012_combat_and_encounters")
    command.downgrade(cfg, "0011_advanced_quest_engine")
    command.upgrade(cfg, "0012_combat_and_encounters")

    eng = create_engine(db_url)
    factory = sessionmaker(bind=eng)
    try:
        with factory() as db:
            db.add(
                EnemyDefinition(
                    code="guard_mob",
                    name="Guard Mob",
                    enemy_type=EnemyType.MINION,
                    level=1,
                    max_hp=50,
                )
            )
            db.commit()
        with pytest.raises(RuntimeError, match="Cannot safely downgrade 0012_combat_and_encounters"):
            command.downgrade(cfg, "0011_advanced_quest_engine")
    finally:
        eng.dispose()
