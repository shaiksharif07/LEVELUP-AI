"""Comprehensive tests for Sprint 8 Module 2: Equipment-Aware Combat & Stat Integration."""

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from alembic import command
from app.api.deps import get_db
from app.core.database import Base
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.equipment_engine import MAX_ENCHANT_LEVEL, EquipmentEngine
from app.main import app
from app.models.combat import (
    CombatActionType,
    CombatEncounter,
    EnemyDefinition,
    EnemyType,
)
from app.models.equipment import Equipment, EquipmentSlot, Loadout
from app.models.hunter import AttributeType, HunterAttributeModel
from app.models.inventory import ItemAffix
from app.models.item import ItemCategory
from app.models.skill import HunterSkill, Skill, SkillCategory, SkillType
from app.models.user import InventoryItem, ItemType, Profile, User, UserRole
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
    code: str = "stone_golem",
    *,
    max_hp: int = 5000,
    attack_power: int = 300,
    defense: int = 10,
    evasion: float = 0.0,
    accuracy: float = 1.0,
    xp_reward: int = 50,
    gold_reward: int = 40,
) -> EnemyDefinition:
    enemy = EnemyDefinition(
        code=code,
        name="Stone Golem",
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
        is_boss=False,
        is_active=True,
    )
    db.add(enemy)
    db.commit()
    db.refresh(enemy)
    return enemy


def test_equipment_engine_validation_enchant_clamp_durability_and_dedup():
    engine = EquipmentEngine()
    owner_id = uuid.uuid4()
    other_id = uuid.uuid4()

    sword = InventoryItem(
        id=uuid.uuid4(),
        user_id=owner_id,
        item_name="Shadow Blade",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        is_equipped=True,
        power_bonus=100,
        enchant_level=30,  # exceeds MAX_ENCHANT_LEVEL=15 -> must clamp to 15 (1.75x)
        current_durability=100,
        max_durability=100,
        properties={"slot": EquipmentSlot.WEAPON_MAIN.value, "stat_modifiers": {"attack_power": 40, "strength": 10}},
    )
    affix_id = uuid.uuid4()
    flat_affix = ItemAffix(
        id=affix_id,
        inventory_item_id=sword.id,
        affix_type="STRENGTH_BOOST",
        stat_name="strength",
        value=6.0,
        is_percentage=False,
    )
    pct_affix = ItemAffix(
        id=uuid.uuid4(),
        inventory_item_id=sword.id,
        affix_type="CRIT_PCT",
        stat_name="attack_power",
        value=25.0,
        is_percentage=True,  # percentage affixes ignored in flat aggregation
    )
    sword.affixes = [flat_affix, flat_affix, pct_affix]

    damaged_armor = InventoryItem(
        id=uuid.uuid4(),
        user_id=owner_id,
        item_name="Cracked Mail",
        item_type=ItemType.ARMOR,
        category=ItemCategory.ARMOR,
        is_equipped=True,
        power_bonus=40,
        enchant_level=0,
        current_durability=10,  # 10% < 20% -> 0.5x multiplier
        max_durability=100,
        properties={"slot": EquipmentSlot.CHEST.value, "stat_modifiers": {"defense": 20, "hp": 100}},
    )
    damaged_armor.affixes = [
        ItemAffix(
            id=uuid.uuid4(),
            inventory_item_id=damaged_armor.id,
            affix_type="VIT_BOOST",
            stat_name="vitality",
            value=8.0,
            is_percentage=False,
        )
    ]

    broken_ring = InventoryItem(
        id=uuid.uuid4(),
        user_id=owner_id,
        item_name="Shattered Ring",
        item_type=ItemType.ARTIFACT,
        category=ItemCategory.ACCESSORY,
        is_equipped=True,
        power_bonus=999,
        current_durability=0,  # broken -> 0.0x, skipped
        max_durability=100,
        properties={"slot": EquipmentSlot.RING.value, "stat_modifiers": {"strength": 999}},
    )
    unequipped = InventoryItem(
        id=uuid.uuid4(),
        user_id=owner_id,
        item_name="Bagged Axe",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        is_equipped=False,
        current_durability=100,
        max_durability=100,
        properties={"stat_modifiers": {"attack_power": 500}},
    )
    foreign_item = InventoryItem(
        id=uuid.uuid4(),
        user_id=other_id,
        item_name="Stolen Relic",
        item_type=ItemType.ARTIFACT,
        category=ItemCategory.ACCESSORY,
        is_equipped=True,
        current_durability=100,
        max_durability=100,
        properties={"slot": EquipmentSlot.ARTIFACT_SLOT_1.value, "stat_modifiers": {"attack_power": 777}},
    )
    wrong_slot = InventoryItem(
        id=uuid.uuid4(),
        user_id=owner_id,
        item_name="Potion In Weapon Slot",
        item_type=ItemType.CONSUMABLE,
        category=ItemCategory.CONSUMABLE,
        is_equipped=True,
        current_durability=100,
        max_durability=100,
        properties={"slot": EquipmentSlot.WEAPON_MAIN.value, "stat_modifiers": {"attack_power": 888}},
    )

    # Pass duplicate sword entry intentionally to verify item deduplication
    totals, meta = engine.calculate_effective_combat_bonuses(
        [sword, sword, damaged_armor, broken_ring, unequipped, foreign_item, wrong_slot],
        owner_id=owner_id,
    )

    expected_mult = 1.0 + (MAX_ENCHANT_LEVEL * 0.05)  # 1.75
    assert totals["attack_power"] == int(round(40 * expected_mult))  # 70 (pct affix excluded)
    assert totals["strength"] == int(round(10 * expected_mult)) + 6  # 18 + 6 = 24 (affix deduped)
    assert totals["defense"] == 10  # 20 * 0.5
    assert totals["hp"] == 50  # 100 * 0.5
    assert totals["vitality"] == 4  # 8 * 0.5
    assert totals["power"] == int(round(100 * expected_mult)) + 20  # 175 + 20 = 195
    assert str(sword.id) in meta["equipped_item_ids"]
    assert str(damaged_armor.id) in meta["equipped_item_ids"]
    assert str(broken_ring.id) in meta["broken_item_ids"]
    assert len(meta["skipped_item_ids"]) == 3


def test_attribute_records_exclude_cached_equipment_bonus_and_include_buffs(env):
    _client, factory = env
    with factory() as db:
        hero = _create_user(db, "attr_hero", level=10)
        enemy = _create_enemy(db, "attr_dummy")
        # Stale cached equipment_bonus=500 must NOT double-count when live gear is evaluated
        db.add(
            HunterAttributeModel(
                user_id=hero.id,
                attribute_type=AttributeType.STRENGTH,
                base_value=20,
                bonus_value=5,
                equipment_bonus=500,
                buff_bonus=3,
            )
        )
        sword = InventoryItem(
            user_id=hero.id,
            item_name="Iron Dagger",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            is_equipped=True,
            current_durability=100,
            max_durability=100,
            properties={"slot": EquipmentSlot.WEAPON_MAIN.value, "stat_modifiers": {"strength": 4}},
        )
        db.add(sword)
        db.commit()
        hero_id, enemy_id = hero.id, enemy.id

    with factory() as db:
        enc = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), hero_id, enemy_id, rng_seed=7
        )
        snap = enc.player_stats_snapshot
        assert snap is not None
        # STR = (20 base + 5 bonus) + 4 gear + 3 buff = 32 (NOT 532)
        assert snap["attribute_totals"]["strength"] == 32
        assert snap["equipment_bonuses"]["strength"] == 4
        assert snap["buff_bonuses"]["strength"] == 3


def test_equipment_changes_actual_combat_damage_and_defense_and_snapshots_stay_immutable(env):
    client, factory = env
    with factory() as db:
        naked = _create_user(db, "eq_naked", level=5)
        geared = _create_user(db, "eq_geared", level=5)
        enemy = _create_enemy(db, "eq_test_golem", max_hp=10000, attack_power=400, defense=20)
        naked_id, geared_id, enemy_id = naked.id, geared.id, enemy.id
        geared_headers = _auth(geared)

        # Equip strong weapon + armor via default Loadout for geared player
        loadout = Loadout(user_id=geared_id, name="Main", is_default=True)
        db.add(loadout)
        db.flush()

        weapon = InventoryItem(
            user_id=geared_id,
            item_name="Monarch Fang",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            is_equipped=True,
            power_bonus=150,
            enchant_level=10,  # +50%
            current_durability=100,
            max_durability=100,
            properties={"stat_modifiers": {"attack_power": 120, "strength": 20}},
        )
        armor = InventoryItem(
            user_id=geared_id,
            item_name="Knight Plate",
            item_type=ItemType.ARMOR,
            category=ItemCategory.ARMOR,
            is_equipped=True,
            power_bonus=60,
            enchant_level=0,
            current_durability=100,
            max_durability=100,
            properties={"stat_modifiers": {"defense": 150, "hp": 500}},
        )
        db.add_all([weapon, armor])
        db.flush()
        db.add_all(
            [
                Equipment(
                    user_id=geared_id,
                    loadout_id=loadout.id,
                    inventory_item_id=weapon.id,
                    slot=EquipmentSlot.WEAPON_MAIN,
                ),
                Equipment(
                    user_id=geared_id,
                    loadout_id=loadout.id,
                    inventory_item_id=armor.id,
                    slot=EquipmentSlot.CHEST,
                ),
            ]
        )
        db.commit()
        weapon_id, loadout_id = weapon.id, str(loadout.id)

    # Start identical-seed encounters for naked and geared hunters
    with factory() as db:
        enc_naked = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), naked_id, enemy_id, rng_seed=1234
        )
        enc_geared = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), geared_id, enemy_id, rng_seed=1234
        )
        assert enc_geared.player_stats_snapshot is not None
        assert enc_naked.player_stats_snapshot is not None
        assert enc_geared.player_stats_snapshot["loadout_id"] == loadout_id
        # +500 flat HP from armor + (+20 * 1.5 = +30 STR) * 5 HP/STR = +650 HP
        assert enc_geared.player_max_hp == enc_naked.player_max_hp + 500 + (30 * 5)
        assert (
            enc_geared.player_stats_snapshot["attack_power"]
            > enc_naked.player_stats_snapshot["attack_power"]
        )
        enc_n_id, enc_g_id = enc_naked.id, enc_geared.id

    # Turn 1 comparison: geared deals strictly more damage & takes strictly less damage
    with factory() as db:
        r_n = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db), naked_id, enc_n_id, CombatActionType.BASIC_ATTACK
        )
        r_g = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db), geared_id, enc_g_id, CombatActionType.BASIC_ATTACK
        )
        p_dmg_naked = next(a.damage_dealt for a in r_n.actions_executed if a.actor == "player")
        p_dmg_geared = next(a.damage_dealt for a in r_g.actions_executed if a.actor == "player")
        e_dmg_naked = next(a.damage_dealt for a in r_n.actions_executed if a.actor == "enemy")
        e_dmg_geared = next(a.damage_dealt for a in r_g.actions_executed if a.actor == "enemy")
        assert p_dmg_geared > p_dmg_naked
        assert e_dmg_geared < e_dmg_naked

    # Now unequip AND break the weapon mid-encounter!
    with factory() as db:
        w = db.get(InventoryItem, weapon_id)
        assert w is not None
        w.is_equipped = False
        w.current_durability = 0
        for eq in db.execute(select(Equipment).where(Equipment.inventory_item_id == weapon_id)).scalars().all():
            db.delete(eq)
        db.commit()

    # Active encounter turn 2 still uses the immutable snapshot from turn 0 (via REST API too)
    resp = client.post(
        f"/api/v1/combat/encounters/{enc_g_id}/actions",
        json={"action_type": "BASIC_ATTACK"},
        headers=geared_headers,
    )
    assert resp.status_code == 200, resp.text
    snap_after = resp.json()["data"]["encounter"]["player_stats_snapshot"]
    assert snap_after["attack_power"] == enc_geared.player_stats_snapshot["attack_power"]
    assert str(weapon_id) in snap_after["equipped_item_ids"]
    p_dmg_turn2_active = next(
        a["damage_dealt"] for a in resp.json()["data"]["actions_executed"] if a["actor"] == "player"
    )
    assert p_dmg_turn2_active > p_dmg_naked * 2

    # A NEW encounter started after unequipping/breaking the weapon reflects reduced stats
    with factory() as db:
        enc_new = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), geared_id, enemy_id, rng_seed=1234
        )
        assert enc_new.player_stats_snapshot is not None
        assert str(weapon_id) not in enc_new.player_stats_snapshot["equipped_item_ids"]
        assert (
            enc_new.player_stats_snapshot["attack_power"]
            < enc_geared.player_stats_snapshot["attack_power"]
        )


def test_legacy_encounter_without_snapshot_and_skill_mp_with_equipment(env):
    _client, factory = env
    with factory() as db:
        mage = _create_user(db, "eq_mage", level=5, gold=0)
        enemy = _create_enemy(db, "eq_mage_target", max_hp=500, gold_reward=75, xp_reward=30)
        staff = InventoryItem(
            user_id=mage.id,
            item_name="Arcane Staff",
            item_type=ItemType.WEAPON,
            category=ItemCategory.WEAPON,
            is_equipped=True,
            current_durability=100,
            max_durability=100,
            properties={"slot": EquipmentSlot.WEAPON_MAIN.value, "stat_modifiers": {"magic_power": 100, "mp": 200}},
        )
        skill = Skill(
            name="Firebolt",
            description="Magic bolt",
            skill_type=SkillType.ACTIVE,
            category=SkillCategory.COMBAT,
            mana_cost=25,
            cooldown_seconds=20,
            scaling={"base_multiplier": 2.0, "per_level_growth": 0.2},
        )
        db.add_all([staff, skill])
        db.flush()
        db.add(HunterSkill(user_id=mage.id, skill_id=skill.id, current_level=1))
        db.commit()
        mage_id, enemy_id, skill_id = mage.id, enemy.id, skill.id

    with factory() as db:
        enc = CombatService().start_encounter(
            SQLAlchemyUnitOfWork(db), mage_id, enemy_id, rng_seed=99
        )
        assert enc.player_stats_snapshot is not None
        assert enc.player_stats_snapshot["equipment_bonuses"]["magic_power"] == 100
        assert enc.player_stats_snapshot["equipment_bonuses"]["mp"] == 200
        # Cast skill: damage uses boosted magic_power, MP decreases by 25
        res = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db),
            mage_id,
            enc.id,
            CombatActionType.SKILL,
            skill_id=skill_id,
        )
        p_log = next(a for a in res.actions_executed if a.actor == "player")
        assert p_log.mp_spent == 25
        assert p_log.damage_dealt == int(2.0 * enc.player_stats_snapshot["magic_power"])
        enc_id = enc.id

    # Simulate legacy pre-0013 encounter where player_stats_snapshot is NULL
    with factory() as db:
        row = db.get(CombatEncounter, enc_id)
        assert row is not None
        row.player_stats_snapshot = None
        db.commit()

    with factory() as db:
        res_legacy = CombatService().submit_action(
            SQLAlchemyUnitOfWork(db), mage_id, enc_id, CombatActionType.BASIC_ATTACK
        )
        assert res_legacy.encounter.player_stats_snapshot is None
        assert res_legacy.encounter.turn_number == 2


def test_migration_0013_upgrade_and_safe_downgrade_guard(tmp_path: Path):
    db_file = tmp_path / "mig0013.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0012_combat_and_encounters")
    command.upgrade(cfg, "0013_combat_player_snapshot")
    # Empty table downgrades cleanly back to 0012
    command.downgrade(cfg, "0012_combat_and_encounters")
    command.upgrade(cfg, "0013_combat_player_snapshot")

    engine = create_engine(db_url)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        u = _create_user(db, "mig0013_user", level=5)
        u_id = u.id.hex
    enc_id = uuid.uuid4()
    with engine.begin() as conn:
        e_id = uuid.uuid4().hex
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            text(
                "INSERT INTO enemy_definitions (id, code, name, enemy_type, level, difficulty_rating, max_hp, attack_power, "
                "magic_power, defense, magic_defense, accuracy, evasion, critical_chance, critical_damage, "
                "xp_reward, gold_reward, is_boss, is_active, created_at, updated_at) "
                "VALUES (:id, 'mig0013_enemy', 'Mig Enemy', 'MINION', 1, 1, 100, 10, 5, 5, 5, 0.9, 0.0, 0.05, 1.5, 10, 10, 0, 1, :ts, :ts)"
            ),
            {"id": e_id, "ts": now_iso},
        )
        conn.execute(
            text(
                "INSERT INTO combat_encounters (id, hunter_id, enemy_id, status, turn_number, player_hp, player_max_hp, "
                "player_mp, player_max_mp, enemy_hp, enemy_max_hp, player_defending, skill_cooldowns, rng_seed, "
                "reward_claimed, player_stats_snapshot, started_at, updated_at) "
                "VALUES (:id, :uid, :eid, 'ACTIVE', 0, 100, 100, 50, 50, 100, 100, 0, '{}', 5, 0, :snap, :ts, :ts)"
            ),
            {
                "id": enc_id.hex,
                "uid": u_id,
                "eid": e_id,
                "snap": '{"snapshot_version": 1}',
                "ts": now_iso,
            },
        )

    with pytest.raises(RuntimeError, match="Cannot safely downgrade 0013_combat_player_snapshot"):
        command.downgrade(cfg, "0012_combat_and_encounters")

    # Verify the encounter and snapshot survived untouched
    with engine.connect() as conn:
        snap_raw = conn.execute(
            text("SELECT player_stats_snapshot FROM combat_encounters WHERE id = :id"),
            {"id": enc_id.hex},
        ).scalar_one()
        assert '"snapshot_version": 1' in str(snap_raw)
    engine.dispose()
