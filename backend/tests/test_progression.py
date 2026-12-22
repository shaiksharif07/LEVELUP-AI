"""Comprehensive integration and unit test suite for Hunter Progression System."""

import uuid
from typing import Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, get_password_hash
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.combat_engine import CombatEngine, CombatParticipant
from app.engines.stat_calculation_engine import StatCalculationEngine
from app.models.achievement import AchievementCategory, AchievementModel
from app.models.hunter import AttributeType
from app.models.skill import Skill, SkillCategory, SkillType
from app.models.title import TitleModel
from app.models.user import Profile, User, UserRole
from app.repositories.achievement_repository import SQLAlchemyAchievementRepository
from app.repositories.hunter_attribute_repository import (
    SQLAlchemyHunterAttributeRepository,
)
from app.repositories.skill_repository import SQLAlchemySkillRepository
from app.repositories.title_repository import SQLAlchemyTitleRepository
from app.schemas.hunter import AllocateAttributePointsRequest
from app.services.achievement_service import AchievementService
from app.services.hunter_attribute_service import HunterAttributeService
from app.services.level_service import LevelService
from app.services.progression_service import ProgressionService
from app.services.skill_service import SkillService
from app.services.title_service import TitleService


@pytest.fixture
def test_user(db_session: Session) -> User:
    user = User(
        email=f"hunter_{uuid.uuid4().hex[:8]}@example.com",
        username=f"hunter_{uuid.uuid4().hex[:8]}",
        hashed_password=get_password_hash("Secret123!"),
        role=UserRole.PLAYER,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(
        user_id=user.id,
        level=1,
        xp=0,
        power_score=100,
        stat_points=10,
        skill_points=2,
    )
    db_session.add(profile)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def auth_headers(test_user: User) -> dict:
    token = create_access_token(subject=str(test_user.id), role=test_user.role.value)
    return {"Authorization": f"Bearer {token}"}


def test_attribute_point_allocation(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyHunterAttributeRepository()
    service = HunterAttributeService(attribute_repository=repo)

    req = AllocateAttributePointsRequest(allocations={AttributeType.STRENGTH: 5, AttributeType.AGILITY: 3})
    resp = service.allocate_attribute_points(uow, test_user.id, req)

    assert resp.unallocated_stat_points == 2
    str_attr = next(a for a in resp.attributes if a.attribute_type == AttributeType.STRENGTH)
    assert str_attr.final_value == 15  # 10 base + 5 bonus


def test_stat_calculation_engine():
    engine = StatCalculationEngine()
    attrs: Dict[AttributeType, int] = {
        AttributeType.STRENGTH: 30,
        AttributeType.AGILITY: 20,
        AttributeType.VITALITY: 25,
        AttributeType.INTELLIGENCE: 15,
        AttributeType.PERCEPTION: 10,
        AttributeType.LUCK: 10,
    }
    result = engine.calculate_stats(attributes=attrs)
    assert result.success is True
    assert result.data is not None
    stats = result.data

    assert stats.attack_power == 190  # 30*5 + 20*2
    assert stats.max_hp == 875  # 100 + 25*25 + 30*5
    assert stats.power_score > 0


def test_combat_engine_resolution():
    engine = CombatEngine()
    attacker = CombatParticipant(
        name="Sung Jinwoo",
        attack_power=350,
        magic_power=100,
        defense=80,
        magic_defense=50,
        accuracy=0.95,
        evasion=0.10,
        critical_chance=0.50,
        critical_damage=2.0,
    )
    defender = CombatParticipant(
        name="Igris",
        attack_power=200,
        magic_power=50,
        defense=100,  # 50% defense mitigation
        magic_defense=50,
        accuracy=0.85,
        evasion=0.05,
        critical_chance=0.10,
        critical_damage=1.5,
    )

    res = engine.execute_combat_round(attacker, defender, attack_type="physical", target_hp=1000, rng_seed=42)
    assert res.success is True
    assert res.data is not None
    assert res.data.is_hit is True
    assert res.data.damage_dealt > 0


def test_level_engine_xp_scaling(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    service = LevelService()

    # Grant 500 XP to level 1 user -> should trigger level up
    payload = service.grant_xp(uow, test_user.id, xp_amount=500, source="boss_raid")
    assert payload.levels_gained >= 1
    assert payload.new_level > 1
    assert payload.stat_points_gained > 0


def test_skill_unlock_and_upgrade(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemySkillRepository()
    service = SkillService(skill_repository=repo)

    skill = Skill(
        name="Ruler's Authority",
        description="Telekinetic force grab",
        skill_type=SkillType.ACTIVE,
        category=SkillCategory.SPECIAL,
        mana_cost=20,
        cooldown_seconds=5,
        required_level=1,
        max_level=5,
        scaling={"base_multiplier": 2.0, "per_level_growth": 0.5},
    )
    uow.db.add(skill)
    db_session.commit()

    hs = service.unlock_or_upgrade_skill(uow, test_user.id, skill.id)
    assert hs.current_level == 1

    exec_payload = service.execute_skill(uow, test_user.id, skill.id, current_mp=50)
    assert exec_payload.damage_multiplier == 2.0


def test_title_and_achievement_services(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    t_repo = SQLAlchemyTitleRepository()
    t_service = TitleService(title_repository=t_repo)

    a_repo = SQLAlchemyAchievementRepository()
    a_service = AchievementService(achievement_repository=a_repo)

    # 1. Title unlock & equip
    title = TitleModel(
        name="Wolf Slayer",
        description="Defeated 100 Lycans",
        priority=1,
        passive_stat_bonuses={"strength": 10},
    )
    uow.db.add(title)
    db_session.commit()

    t_service.unlock_title(uow, test_user.id, title.id)
    assoc = t_service.equip_title(uow, test_user.id, title.id)
    assert assoc.is_active is True

    # 2. Achievement tracking
    achievement = AchievementModel(
        name="First Awakening",
        description="Reach Level 2",
        category=AchievementCategory.LEVEL,
        target_threshold=1,
        gold_reward=500,
    )
    uow.db.add(achievement)
    db_session.commit()

    progress = a_service.track_achievement_progress(uow, test_user.id, achievement.id, increment_by=1)
    assert progress.is_completed is True


def test_full_progression_pipeline(db_session: Session, test_user: User):
    uow = SQLAlchemyUnitOfWork(db_session)
    service = ProgressionService()

    payload = service.process_progression_reward(
        uow=uow,
        user_id=test_user.id,
        xp_gained=1000,
        gold_gained=250,
        source="red_gate_clear",
    )
    assert payload.new_level > 1
    assert payload.new_power_score > 0
    assert payload.calculated_stats.max_hp > 0


def test_hunter_api_endpoints(client: TestClient, auth_headers: dict):
    # 1. GET /api/v1/hunter/attributes
    res_attrs = client.get("/api/v1/hunter/attributes", headers=auth_headers)
    assert res_attrs.status_code == 200
    assert len(res_attrs.json()["attributes"]) == 6

    # 2. GET /api/v1/progression/stats
    res_stats = client.get("/api/v1/progression/stats", headers=auth_headers)
    assert res_stats.status_code == 200
    assert res_stats.json()["attack_power"] > 0
