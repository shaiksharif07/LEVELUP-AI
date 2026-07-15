from datetime import datetime, timedelta, timezone

import pytest

from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines import QuestLifecycleEngine
from app.engines.quest_lifecycle_engine import (
    InvalidQuestStateTransition,
)
from app.models.quest import (
    HunterQuest,
    Quest,
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestReward,
    QuestStatus,
    RewardType,
)
from app.models.user import HunterAttribute, Profile, User


def test_quest_lifecycle_state_machine(db_session) -> None:
    # 1. Setup User, Profile, and Quest/HunterQuest
    user = User(
        username="shadow_monarch", email="sung@levelup.ai", hashed_password="fake"
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=10, streak=0, power_score=2000)
    db_session.add(profile)

    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.flush()

    quest = Quest(
        title="Double Dungeon Survival",
        description="Survive the Cartenon Temple.",
        frequency=QuestFrequency.NONE,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.LEGENDARY,
        difficulty_score=100,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    db_session.add(quest)
    db_session.flush()

    # Seed Quest rewards
    reward = QuestReward(
        quest_id=quest.id, reward_type=RewardType.XP, value=5000, metadata_json={}
    )
    db_session.add(reward)

    hq = HunterQuest(
        hunter_id=user.id,
        quest_id=quest.id,
        status=QuestStatus.AVAILABLE,
        current_progress=0,
        target_progress=10,
        completion_percentage=0.0,
        accepted_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db_session.add(hq)
    db_session.commit()

    uow = SQLAlchemyUnitOfWork(db_session)
    engine = QuestLifecycleEngine()

    # Test AVAILABLE -> ACCEPTED
    hq, events = engine.accept_quest(uow, hq.id)
    assert hq.status == QuestStatus.ACCEPTED
    assert len(events) == 1
    assert events[0].event_type.value == "quest_accepted"

    # Invalid Transition test: Cannot accept accepted quest
    with pytest.raises(InvalidQuestStateTransition):
        engine.accept_quest(uow, hq.id)

    # Test ACCEPTED -> IN_PROGRESS
    hq, events = engine.start_quest(uow, hq.id)
    assert hq.status == QuestStatus.IN_PROGRESS
    assert len(events) == 1
    assert events[0].event_type.value == "quest_started"

    # Test Progress update: incrementing by 5 (should not complete)
    hq, events = engine.update_progress(uow, hq.id, 5)
    assert hq.current_progress == 5
    assert hq.completion_percentage == 50.0
    assert hq.status == QuestStatus.IN_PROGRESS
    assert len(events) == 0

    # Test Progress update: reaching target (should automatically set status to COMPLETED)
    hq, events = engine.update_progress(uow, hq.id, 5)
    assert hq.current_progress == 10
    assert hq.completion_percentage == 100.0
    assert hq.status == QuestStatus.COMPLETED
    assert len(events) == 1
    assert events[0].event_type.value == "quest_completed"

    # Test COMPLETED -> VERIFIED
    hq, events = engine.verify_quest(uow, hq.id)
    assert hq.status == QuestStatus.VERIFIED
    assert len(events) == 1
    assert events[0].event_type.value == "quest_verified"

    # Test VERIFIED -> REWARDED
    hq, events = engine.reward_quest(uow, hq.id)
    assert hq.status == QuestStatus.REWARDED
    assert hq.completed_at is not None
    assert len(events) == 1
    assert events[0].event_type.value == "quest_rewarded"

    # Test Idempotency: Reward again should return early
    hq, events = engine.reward_quest(uow, hq.id)
    assert hq.status == QuestStatus.REWARDED
    assert len(events) == 0

    # Test REWARDED -> ARCHIVED
    hq, events = engine.archive_quest(uow, hq.id)
    assert hq.status == QuestStatus.ARCHIVED
    assert len(events) == 1
    assert events[0].event_type.value == "quest_archived"


def test_quest_expiry(db_session) -> None:
    user = User(username="exp_user", email="exp@levelup.ai", hashed_password="fake")
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=1, streak=0, power_score=100)
    db_session.add(profile)

    quest = Quest(
        title="Timed Quest",
        description="Flee in time.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    db_session.add(quest)
    db_session.flush()

    hq = HunterQuest(
        hunter_id=user.id,
        quest_id=quest.id,
        status=QuestStatus.ACCEPTED,
        current_progress=0,
        target_progress=1,
        completion_percentage=0.0,
        expires_at=datetime.now(timezone.utc)
        - timedelta(seconds=10),  # already expired
    )
    db_session.add(hq)
    db_session.commit()

    uow = SQLAlchemyUnitOfWork(db_session)
    engine = QuestLifecycleEngine()
    hq, events = engine.expire_quest(uow, hq.id)
    assert hq.status == QuestStatus.FAILED
    assert len(events) == 1
    assert events[0].event_type.value == "quest_expired"
