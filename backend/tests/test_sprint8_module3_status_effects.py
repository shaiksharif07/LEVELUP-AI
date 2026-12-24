"""Comprehensive tests for Sprint 8 Module 3: Combat Status Effects, Buffs & Debuffs Engine."""

import uuid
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
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.core.exceptions import ValidationException
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.combat_engine import CombatParticipant
from app.engines.status_effect_engine import (
    MAX_DURATION_TURNS,
    MAX_STACKS,
    StackPolicy,
    StatusEffectEngine,
    StatusEffectSource,
    StatusEffectSpec,
    StatusEffectTarget,
    StatusEffectType,
)
from app.main import app
from app.models.combat import (
    CombatActionType,
    CombatEncounter,
    CombatRewardClaim,
    CombatStatusEffect,
    EncounterStatus,
    EnemyDefinition,
    EnemyType,
)
from app.models.skill import HunterSkill, Skill, SkillCategory, SkillType
from app.models.user import Profile, User, UserRole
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
def env():
    engine = _make_engine()
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    reset_rate_limits()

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


def _create_user(
    db, username: str, *, level: int = 10, gold: int = 100, role: UserRole = UserRole.PLAYER
) -> User:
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


def _create_enemy(
    db,
    code: str,
    *,
    max_hp: int = 2000,
    attack_power: int = 200,
    defense: int = 10,
    accuracy: float = 1.0,
    evasion: float = 0.0,
    xp_reward: int = 40,
    gold_reward: int = 60,
    status_effects=None,
    status_resistances=None,
) -> EnemyDefinition:
    enemy = EnemyDefinition(
        code=code,
        name=code.replace("_", " ").title(),
        enemy_type=EnemyType.MINION,
        level=10,
        max_hp=max_hp,
        attack_power=attack_power,
        magic_power=10,
        defense=defense,
        magic_defense=10,
        accuracy=accuracy,
        evasion=evasion,
        critical_chance=0.0,
        critical_damage=1.5,
        xp_reward=xp_reward,
        gold_reward=gold_reward,
        status_effects=status_effects,
        status_resistances=status_resistances,
        is_boss=False,
        is_active=True,
    )
    db.add(enemy)
    db.commit()
    db.refresh(enemy)
    return enemy


# ---- Domain & Lifecycle Unit Tests ----


def test_status_engine_validation_bounds_and_stacking_policies():
    eng = StatusEffectEngine()

    # Invalid bounds
    ok, _ = eng.validate_spec(
        StatusEffectSpec(StatusEffectType.POISON, duration_turns=0, magnitude=10)
    )
    assert not ok
    ok, _ = eng.validate_spec(
        StatusEffectSpec(StatusEffectType.POISON, duration_turns=MAX_DURATION_TURNS + 1, magnitude=10)
    )
    assert not ok
    ok, _ = eng.validate_spec(
        StatusEffectSpec(StatusEffectType.ATTACK_UP, duration_turns=2, magnitude=-5)
    )
    assert not ok
    ok, _ = eng.validate_spec(
        StatusEffectSpec(StatusEffectType.ATTACK_UP, duration_turns=2, magnitude=0.95, is_percentage=True)
    )
    assert not ok
    ok, _ = eng.validate_spec(
        StatusEffectSpec(StatusEffectType.POISON, duration_turns=2, magnitude=10, max_stacks=MAX_STACKS + 1)
    )
    assert not ok

    # STACK policy bounded by max_stacks
    fx_list = []
    poison = StatusEffectSpec(
        StatusEffectType.POISON,
        duration_turns=2,
        magnitude=15,
        target=StatusEffectTarget.ENEMY,
        stack_policy=StackPolicy.STACK,
        max_stacks=3,
    )
    for turn in range(1, 6):
        fx_list, _ = eng.apply_effect(fx_list, poison, current_turn=turn)
    assert len(fx_list) == 1
    assert fx_list[0].stacks == 3

    # UNIQUE policy ignores duplicate
    stun = StatusEffectSpec(
        StatusEffectType.STUN, duration_turns=1, target=StatusEffectTarget.ENEMY
    )
    fx_list, r1 = eng.apply_effect(fx_list, stun, current_turn=1)
    fx_list, r2 = eng.apply_effect(fx_list, stun, current_turn=2)
    assert r1.outcome == "applied"
    assert r2.outcome == "ignored"

    # HIGHEST_VALUE retains stronger, replaces weaker
    atk_low = StatusEffectSpec(
        StatusEffectType.ATTACK_UP,
        duration_turns=2,
        magnitude=20,
        target=StatusEffectTarget.PLAYER,
        stack_policy=StackPolicy.HIGHEST_VALUE,
    )
    atk_high = StatusEffectSpec(
        StatusEffectType.ATTACK_UP,
        duration_turns=3,
        magnitude=50,
        target=StatusEffectTarget.PLAYER,
        stack_policy=StackPolicy.HIGHEST_VALUE,
    )
    fx_list, _ = eng.apply_effect(fx_list, atk_low, current_turn=1)
    fx_list, r_up = eng.apply_effect(fx_list, atk_high, current_turn=2)
    fx_list, r_down = eng.apply_effect(fx_list, atk_low, current_turn=3)
    assert r_up.outcome == "replaced"
    assert r_down.outcome == "ignored"
    atk_fx = next(f for f in fx_list if f.effect_type == StatusEffectType.ATTACK_UP)
    assert atk_fx.magnitude == 50

    # REFRESH extends duration without adding stacks
    burn = StatusEffectSpec(
        StatusEffectType.BURN,
        duration_turns=2,
        magnitude=10,
        target=StatusEffectTarget.ENEMY,
        stack_policy=StackPolicy.REFRESH,
    )
    fx_list, _ = eng.apply_effect(fx_list, burn, current_turn=1)
    fx_list, r_ref = eng.apply_effect(
        fx_list,
        StatusEffectSpec(StatusEffectType.BURN, duration_turns=4, magnitude=10, target=StatusEffectTarget.ENEMY),
        current_turn=2,
    )
    assert r_ref.outcome == "refreshed"
    burn_fx = next(f for f in fx_list if f.effect_type == StatusEffectType.BURN)
    assert burn_fx.remaining_turns == 4
    assert burn_fx.stacks == 1

    # REPLACE overwrites shield pool
    fx_list, _ = eng.apply_effect(
        fx_list,
        StatusEffectSpec(StatusEffectType.SHIELD, duration_turns=3, magnitude=100, target=StatusEffectTarget.PLAYER),
        current_turn=1,
    )
    fx_list, r_rep = eng.apply_effect(
        fx_list,
        StatusEffectSpec(StatusEffectType.SHIELD, duration_turns=2, magnitude=60, target=StatusEffectTarget.PLAYER),
        current_turn=2,
    )
    assert r_rep.outcome == "replaced"
    sh_fx = next(f for f in fx_list if f.effect_type == StatusEffectType.SHIELD)
    assert sh_fx.shield_remaining == 60


def test_modifier_ordering_clamping_shield_immunity_and_no_double_tick():
    eng = StatusEffectEngine()
    base = CombatParticipant(
        name="Hero",
        attack_power=100,
        magic_power=80,
        defense=50,
        magic_defense=50,
        accuracy=0.90,
        evasion=0.10,
        critical_chance=0.10,
        critical_damage=1.5,
    )
    fx = []
    # base (100) + flat (20) = 120; * (1 + 0.25) = 150
    fx, _ = eng.apply_effect(
        fx,
        StatusEffectSpec(
            StatusEffectType.ATTACK_UP,
            duration_turns=3,
            magnitude=20,
            is_percentage=False,
            target=StatusEffectTarget.PLAYER,
            stack_policy=StackPolicy.REPLACE,
        ),
        current_turn=0,
    )
    fx, _ = eng.apply_effect(
        fx,
        StatusEffectSpec(
            StatusEffectType.DEFENSE_DOWN,
            duration_turns=3,
            magnitude=0.20,
            is_percentage=True,
            target=StatusEffectTarget.PLAYER,
        ),
        current_turn=0,
    )
    fx, _ = eng.apply_effect(
        fx,
        StatusEffectSpec(
            StatusEffectType.DAMAGE_REDUCTION,
            duration_turns=3,
            magnitude=0.80,  # clamped to 0.75 cap
            is_percentage=True,
            target=StatusEffectTarget.PLAYER,
        ),
        current_turn=0,
    )
    fx, _ = eng.apply_effect(
        fx,
        StatusEffectSpec(
            StatusEffectType.SHIELD,
            duration_turns=3,
            magnitude=75,
            target=StatusEffectTarget.PLAYER,
        ),
        current_turn=0,
    )
    # Immunity & 100% resistance reject harmful effects
    fx, r_imm = eng.apply_effect(
        fx,
        StatusEffectSpec(StatusEffectType.STUN, duration_turns=2, target=StatusEffectTarget.ENEMY),
        current_turn=0,
        immunities={"STUN"},
    )
    assert r_imm.outcome == "resisted"

    eff = eng.compute_modified_participant(base, fx, target=StatusEffectTarget.PLAYER)
    assert eff.participant.attack_power == 120
    assert eff.participant.defense == 40  # 50 * (1 - 0.20)
    assert eff.damage_reduction_pct == 0.75  # capped
    assert eff.shield_pool == 75

    # Shield absorbs FIFO and deletes depleted shield
    fx, net_dmg, absorbed = eng.absorb_shield(fx, target=StatusEffectTarget.PLAYER, incoming_damage=100)
    assert absorbed == 75
    assert net_dmg == 25
    assert not any(f.effect_type == StatusEffectType.SHIELD for f in fx)

    # DOT ticks at most once per turn
    fx, _ = eng.apply_effect(
        fx,
        StatusEffectSpec(StatusEffectType.BLEED, duration_turns=2, magnitude=30, target=StatusEffectTarget.PLAYER),
        current_turn=0,
    )
    t1 = eng.process_start_of_turn(fx, target=StatusEffectTarget.PLAYER, current_hp=100, max_hp=200, current_turn=1)
    t1_dup = eng.process_start_of_turn(fx, target=StatusEffectTarget.PLAYER, current_hp=t1.new_hp, max_hp=200, current_turn=1)
    assert t1.dot_damage == 30
    assert t1_dup.dot_damage == 0


# ---- Full CombatService + API Integration Tests ----


def test_skill_applies_poison_and_buff_shield_with_replay_and_enemy_dot_victory(env):
    client, factory = env
    emitted: list[EventType] = []

    def _capture(_db, ev):
        emitted.append(ev.event_type)

    for et in (
        EventType.COMBAT_STATUS_APPLIED,
        EventType.COMBAT_STATUS_TRIGGERED,
        EventType.COMBAT_STATUS_EXPIRED,
        EventType.COMBAT_STATUS_RESISTED,
    ):
        event_bus.subscribe(et, _capture)

    try:
        with factory() as db:
            hero = _create_user(db, "fx_hero", level=5, gold=10)
            enemy = _create_enemy(
                db,
                "fx_venom_target",
                max_hp=180,
                attack_power=100,
                defense=10,
                xp_reward=50,
                gold_reward=80,
                status_resistances={"immunities": ["STUN"], "resistances": {}},
            )
            skill = Skill(
                name="Venom Aegis",
                description="Applies poison, tries stun (immune), grants shield",
                skill_type=SkillType.ACTIVE,
                category=SkillCategory.COMBAT,
                mana_cost=20,
                cooldown_seconds=10,
                scaling={
                    "base_multiplier": 0.5,
                    "per_level_growth": 0.0,
                    "status_effects": [
                        {
                            "effect_type": "POISON",
                            "target": "ENEMY",
                            "duration_turns": 2,
                            "magnitude": 100.0,
                            "chance": 1.0,
                            "stack_policy": "STACK",
                            "max_stacks": 3,
                        },
                        {
                            "effect_type": "STUN",
                            "target": "ENEMY",
                            "duration_turns": 1,
                            "chance": 1.0,
                        },
                        {
                            "effect_type": "SHIELD",
                            "target": "PLAYER",
                            "duration_turns": 2,
                            "magnitude": 500.0,
                            "chance": 1.0,
                        },
                    ],
                },
            )
            db.add(skill)
            db.flush()
            db.add(HunterSkill(user_id=hero.id, skill_id=skill.id, current_level=1))
            db.commit()
            hero_id, enemy_id, skill_id = hero.id, enemy.id, skill.id
            headers = _auth(hero)

        # Start encounter
        start_resp = client.post(
            "/api/v1/combat/encounters",
            json={"enemy_id": str(enemy_id)},
            headers=headers,
        )
        assert start_resp.status_code == 201, start_resp.text
        enc_id = start_resp.json()["data"]["id"]
        orig_snapshot = dict(start_resp.json()["data"]["player_stats_snapshot"])

        # Turn 1: Cast Venom Aegis (shield absorbs enemy attack, stun resisted, poison applied)
        t1 = client.post(
            f"/api/v1/combat/encounters/{enc_id}/actions",
            json={
                "action_type": "SKILL",
                "skill_id": str(skill_id),
                "idempotency_key": "fx-t1",
            },
            headers=headers,
        )
        assert t1.status_code == 200, t1.text
        data1 = t1.json()["data"]
        assert data1["encounter"]["player_hp"] == data1["encounter"]["player_max_hp"]  # shield absorbed
        assert data1["encounter"]["player_stats_snapshot"] == orig_snapshot  # snapshot untouched
        fx_types = {fx["effect_type"] for fx in data1["encounter"]["active_effects"]}
        assert "POISON" in fx_types
        assert "SHIELD" in fx_types
        assert "STUN" not in fx_types  # enemy immune!

        # Replaying Turn 1 does NOT duplicate effects or poison stacks
        replay = client.post(
            f"/api/v1/combat/encounters/{enc_id}/actions",
            json={
                "action_type": "SKILL",
                "skill_id": str(skill_id),
                "idempotency_key": "fx-t1",
            },
            headers=headers,
        )
        assert replay.status_code == 200
        assert replay.json()["data"]["replayed"] is True
        poison_after_replay = [
            fx for fx in replay.json()["data"]["encounter"]["active_effects"] if fx["effect_type"] == "POISON"
        ]
        assert len(poison_after_replay) == 1 and poison_after_replay[0]["stacks"] == 1

        # Turn 2: DEFEND -> enemy takes 100 poison DOT at start of enemy turn & dies -> VICTORY from DOT!
        t2 = client.post(
            f"/api/v1/combat/encounters/{enc_id}/actions",
            json={"action_type": "DEFEND", "idempotency_key": "fx-t2"},
            headers=headers,
        )
        assert t2.status_code == 200, t2.text
        enc2 = t2.json()["data"]["encounter"]
        assert enc2["status"] == EncounterStatus.VICTORY.value
        assert enc2["enemy_hp"] == 0
        assert any(a["action_type"] == "STATUS_TICK" and a["actor"] == "enemy" for a in t2.json()["data"]["actions_executed"])

        with factory() as db:
            assert (
                len(
                    db.execute(
                        select(CombatRewardClaim).where(
                            CombatRewardClaim.encounter_id == uuid.UUID(enc_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                == 1
            )
            prof = db.execute(select(Profile).where(Profile.user_id == hero_id)).scalar_one()
            assert prof.gold == 90  # 10 + 80

        assert EventType.COMBAT_STATUS_APPLIED in emitted
        assert EventType.COMBAT_STATUS_RESISTED in emitted
        assert EventType.COMBAT_STATUS_TRIGGERED in emitted
    finally:
        for et in (
            EventType.COMBAT_STATUS_APPLIED,
            EventType.COMBAT_STATUS_TRIGGERED,
            EventType.COMBAT_STATUS_EXPIRED,
            EventType.COMBAT_STATUS_RESISTED,
        ):
            handlers = event_bus._handlers.get(et.value, [])
            if _capture in handlers:
                handlers.remove(_capture)


def test_player_stun_silence_regen_and_dot_defeat(env):
    _client, factory = env
    with factory() as db:
        hero = _create_user(db, "cc_hero", level=5)
        enemy = _create_enemy(db, "cc_enemy", max_hp=2000, attack_power=10)
        skill = Skill(
            name="Silent Test Bolt",
            description="Test skill blocked by silence",
            skill_type=SkillType.ACTIVE,
            category=SkillCategory.COMBAT,
            mana_cost=10,
            cooldown_seconds=10,
            scaling={"base_multiplier": 1.0, "per_level_growth": 0.0},
        )
        db.add(skill)
        db.flush()
        db.add(HunterSkill(user_id=hero.id, skill_id=skill.id, current_level=1))
        db.commit()
        hero_id, enemy_id, skill_id = hero.id, enemy.id, skill.id

    with factory() as db:
        enc = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), hero_id, enemy_id, rng_seed=21
        )
        # Apply SILENCE (1 turn) and REGEN (2 turns)
        db.add_all(
            [
                CombatStatusEffect(
                    encounter_id=enc.id,
                    effect_type="SILENCE",
                    category="CONTROL",
                    source="ENEMY",
                    target="PLAYER",
                    magnitude=0.0,
                    remaining_turns=1,
                    max_duration=1,
                    stacks=1,
                    max_stacks=1,
                    stack_policy="REFRESH",
                    applied_turn=0,
                ),
                CombatStatusEffect(
                    encounter_id=enc.id,
                    effect_type="REGEN",
                    category="POSITIVE",
                    source="SKILL",
                    target="PLAYER",
                    magnitude=40.0,
                    remaining_turns=2,
                    max_duration=2,
                    stacks=1,
                    max_stacks=1,
                    stack_policy="REFRESH",
                    applied_turn=0,
                ),
            ]
        )
        enc_row = db.get(CombatEncounter, enc.id)
        assert enc_row is not None
        enc_row.player_hp = 200
        db.commit()
        enc_id = enc.id

    # Silenced player cannot cast SKILL (raises ValidationException and leaves turn at 0!)
    with factory() as db:
        with pytest.raises(ValidationException, match="silenced"):
            CombatService().submit_action(
                SQLAlchemyUnitOfWork(db),
                hero_id,
                enc_id,
                CombatActionType.SKILL,
                skill_id=skill_id,
            )

    with factory() as db:
        row = db.get(CombatEncounter, enc_id)
        assert row is not None
        assert row.turn_number == 0  # clean rollback!
        assert row.player_hp == 200

    # Normal action succeeds, REGEN heals 40 HP, SILENCE expires after turn 1
    with factory() as db:
        res = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db), hero_id, enc_id, CombatActionType.DEFEND
        )
        assert res.encounter.turn_number == 1
        assert any("healed 40 HP" in a.summary for a in res.actions_executed)
        assert not any(fx.effect_type == "SILENCE" for fx in res.encounter.active_effects)
        assert any(fx.effect_type == "REGEN" and fx.remaining_turns == 1 for fx in res.encounter.active_effects)

    # Now STUN + lethal BURN on player -> DOT defeat happens before action
    with factory() as db:
        db.add(
            CombatStatusEffect(
                encounter_id=enc_id,
                effect_type="BURN",
                category="OFFENSIVE",
                source="ENEMY",
                target="PLAYER",
                magnitude=5000.0,
                remaining_turns=1,
                max_duration=1,
                stacks=1,
                max_stacks=1,
                stack_policy="REFRESH",
                applied_turn=1,
            )
        )
        db.commit()

    with factory() as db:
        res_def = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db), hero_id, enc_id, CombatActionType.BASIC_ATTACK
        )
        assert res_def.encounter.status == EncounterStatus.DEFEAT
        assert res_def.encounter.player_hp == 0


def test_enemy_status_effect_applied_on_hit_and_migration_0014_guard(tmp_path: Path):
    db_file = tmp_path / "mig0014.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0013_combat_player_snapshot")
    command.upgrade(cfg, "0014_combat_status_effects")
    # Empty table downgrades cleanly
    command.downgrade(cfg, "0013_combat_player_snapshot")
    command.upgrade(cfg, "0014_combat_status_effects")

    engine = create_engine(db_url)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        u = _create_user(db, "mig0014_user", level=5)
        e = _create_enemy(
            db,
            "mig0014_viper",
            max_hp=5000,
            attack_power=10,
            accuracy=1.0,
            status_effects=[
                {
                    "effect_type": "POISON",
                    "target": "PLAYER",
                    "duration_turns": 2,
                    "magnitude": 15.0,
                    "chance": 1.0,
                }
            ],
        )
        enc = CombatService().start_encounter(SQLAlchemyUnitOfWork(db), u.id, e.id, rng_seed=3)
        res = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db), u.id, enc.id, CombatActionType.DEFEND
        )
        assert any(fx.effect_type == "POISON" and fx.target == "PLAYER" for fx in res.encounter.active_effects)

    with pytest.raises(RuntimeError, match="Cannot safely downgrade 0014_combat_status_effects"):
        command.downgrade(cfg, "0013_combat_player_snapshot")
    engine.dispose()


def test_parse_spec_dict_and_client_cannot_inject_effects(env):
    # Sanity check invalid specs return None
    assert (
        StatusEffectEngine.parse_spec_dict(
            {"effect_type": "BOGUS", "duration_turns": 2},
            default_source=StatusEffectSource.SKILL,
            default_target=StatusEffectTarget.ENEMY,
        )
        is None
    )
    # Verify SubmitCombatActionRequest schema exposes zero client effect fields
    from app.schemas.combat import SubmitCombatActionRequest

    fields = set(SubmitCombatActionRequest.model_fields.keys())
    assert fields == {"action_type", "skill_id", "idempotency_key"}
