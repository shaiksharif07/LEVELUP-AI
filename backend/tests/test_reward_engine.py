import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.core.events import EventType, event_bus
from app.engines.reward_engine import (
    DuplicateRewardException,
    InvalidRewardException,
    RewardCommand,
    RewardEngine,
    RewardSource,
)
from app.models.quest import (
    HunterQuest,
    Quest,
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestStatus,
    RewardType,
)
from app.models.user import (
    HunterTimeline,
    InventoryItem,
    ItemType,
    Profile,
    User,
    XPHistory,
)


def _setup_test_user(db_session) -> uuid.UUID:
    user = User(
        username="shadow_hunter", email="hunter@levelup.ai", hashed_password="fake"
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=1, streak=0, power_score=100)
    db_session.add(profile)
    db_session.flush()
    return user.id


def test_reward_engine_xp_and_level_up(db_session) -> None:
    user_id = _setup_test_user(db_session)
    db_session.commit()

    # Base profile should be level 1
    profile = db_session.get(Profile, user_id)
    assert profile.level == 1
    assert profile.xp == 0

    # Grant 120 XP (level 1 -> 2 requires 100 XP)
    engine = RewardEngine()
    commands = [RewardCommand(reward_type=RewardType.XP, value=120)]
    result = engine.grant_rewards(db_session, user_id, commands, RewardSource.QUEST)

    assert result.success is True
    assert result.summary.xp_granted == 120

    # Verify database updates
    db_session.expire_all()
    profile = db_session.get(Profile, user_id)
    assert profile.level == 2
    assert profile.xp == 20  # 120 - 100 = 20
    assert profile.stat_points == 5  # Level up attribute point reward

    # Check XP History log
    histories = (
        db_session.execute(select(XPHistory).where(XPHistory.user_id == user_id))
        .scalars()
        .all()
    )
    assert len(histories) == 1
    assert histories[0].amount == 120
    assert histories[0].source == "Quest"


def test_reward_engine_gold_and_timeline(db_session) -> None:
    user_id = _setup_test_user(db_session)
    db_session.commit()

    # Grant 50 Gold
    engine = RewardEngine()
    commands = [RewardCommand(reward_type=RewardType.GOLD, value=50)]
    result = engine.grant_rewards(
        db_session, user_id, commands, RewardSource.DAILY_LOGIN
    )

    assert result.success is True
    assert result.summary.gold_granted == 50

    db_session.expire_all()
    profile = db_session.get(Profile, user_id)
    assert profile.gold == 50

    # Check Timeline entry
    timeline = (
        db_session.execute(
            select(HunterTimeline).where(HunterTimeline.user_id == user_id)
        )
        .scalars()
        .all()
    )
    assert len(timeline) == 1
    assert timeline[0].title == "Received Rewards from Daily_login"
    assert "50 Gold" in timeline[0].details


def test_reward_engine_item_title_artifact(db_session) -> None:
    user_id = _setup_test_user(db_session)
    db_session.commit()

    engine = RewardEngine()
    commands = [
        RewardCommand(
            reward_type=RewardType.ITEM,
            value=2,
            metadata={
                "item_name": "HP Potion",
                "item_type": "consumable",
                "rarity": "Common",
            },
        ),
        RewardCommand(
            reward_type=RewardType.TITLE,
            value=1,
            metadata={
                "title_name": "Demon Slayer",
                "rarity": "Legendary",
                "power_bonus": 100,
            },
        ),
        RewardCommand(
            reward_type=RewardType.ARTIFACT,
            value=1,
            metadata={
                "artifact_name": "Orb of Monarch",
                "rarity": "Epic",
                "power_bonus": 50,
            },
        ),
    ]
    result = engine.grant_rewards(
        db_session, user_id, commands, RewardSource.ACHIEVEMENT
    )

    assert result.success is True
    assert "HP Potion" in result.summary.items_granted
    assert "Demon Slayer" in result.summary.titles_granted
    assert "Orb of Monarch" in result.summary.artifacts_granted

    # Verify items exist in inventory
    db_session.expire_all()
    items = (
        db_session.execute(
            select(InventoryItem).where(InventoryItem.user_id == user_id)
        )
        .scalars()
        .all()
    )
    assert len(items) == 3

    types = {i.item_type: i for i in items}
    assert ItemType.CONSUMABLE in types
    assert types[ItemType.CONSUMABLE].item_name == "HP Potion"
    assert types[ItemType.CONSUMABLE].quantity == 2

    assert ItemType.TITLE in types
    assert types[ItemType.TITLE].item_name == "Demon Slayer"
    assert types[ItemType.TITLE].rarity == "Legendary"
    assert types[ItemType.TITLE].power_bonus == 100

    assert ItemType.ARTIFACT in types
    assert types[ItemType.ARTIFACT].item_name == "Orb of Monarch"
    assert types[ItemType.ARTIFACT].rarity == "Epic"
    assert types[ItemType.ARTIFACT].power_bonus == 50


def test_reward_engine_attribute_points(db_session) -> None:
    user_id = _setup_test_user(db_session)
    db_session.commit()

    engine = RewardEngine()
    commands = [RewardCommand(reward_type=RewardType.STAT_POINTS, value=15)]
    result = engine.grant_rewards(db_session, user_id, commands, RewardSource.ADMIN)

    assert result.success is True
    assert result.summary.attributes_granted["stat_points"] == 15

    db_session.expire_all()
    profile = db_session.get(Profile, user_id)
    assert profile.stat_points == 15


def test_reward_engine_idempotency(db_session) -> None:
    user_id = _setup_test_user(db_session)
    quest_id = uuid.uuid4()

    # Setup a Quest in the database
    quest = Quest(
        id=quest_id,
        title="Survival",
        description="Flee",
        frequency=QuestFrequency.NONE,
        domain=QuestDomain.CUSTOM,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.EASY,
        quest_source="admin",
        generated_at=datetime.now(timezone.utc),
    )
    db_session.add(quest)
    db_session.flush()

    # Setup HunterQuest in REWARDED state
    hq = HunterQuest(
        hunter_id=user_id,
        quest_id=quest_id,
        status=QuestStatus.REWARDED,
        current_progress=1,
        target_progress=1,
        completion_percentage=100.0,
    )
    db_session.add(hq)
    db_session.commit()

    # Attempt to reward again through RewardEngine
    engine = RewardEngine()
    commands = [RewardCommand(reward_type=RewardType.XP, value=100)]

    with pytest.raises(DuplicateRewardException):
        engine.grant_rewards(
            db_session, user_id, commands, RewardSource.QUEST, quest_id=quest_id
        )


def test_reward_engine_rollback_on_failure(db_session) -> None:
    user_id = _setup_test_user(db_session)
    db_session.commit()

    engine = RewardEngine()
    # Batch containing 1 valid command (XP) and 1 invalid command (negative Gold)
    commands = [
        RewardCommand(reward_type=RewardType.XP, value=50),
        RewardCommand(
            reward_type=RewardType.GOLD, value=-20
        ),  # Should trigger validation exception
    ]

    with pytest.raises(InvalidRewardException):
        engine.grant_rewards(db_session, user_id, commands, RewardSource.QUEST)

    # Ensure no database updates persisted due to transaction rollback
    db_session.expire_all()
    profile = db_session.get(Profile, user_id)
    assert profile.xp == 0
    assert profile.gold == 0

    histories = (
        db_session.execute(select(XPHistory).where(XPHistory.user_id == user_id))
        .scalars()
        .all()
    )
    assert len(histories) == 0


def test_reward_engine_events_emitted_only_after_commit(db_session) -> None:
    user_id = _setup_test_user(db_session)
    db_session.commit()

    emitted_events = []

    def handle_reward_event(db, event) -> None:
        emitted_events.append(event)

    event_bus.subscribe(EventType.REWARD_GRANTED, handle_reward_event)
    event_bus.subscribe(EventType.XP_GRANTED, handle_reward_event)
    event_bus.subscribe(EventType.GOLD_GRANTED, handle_reward_event)

    engine = RewardEngine()
    commands = [
        RewardCommand(reward_type=RewardType.XP, value=10),
        RewardCommand(reward_type=RewardType.GOLD, value=20),
    ]

    result = engine.grant_rewards(db_session, user_id, commands, RewardSource.EVENT)
    assert result.success is True

    # Assert correct number and types of events emitted
    assert len(emitted_events) >= 3
    event_types = {e.event_type for e in emitted_events}
    assert EventType.REWARD_GRANTED in event_types
    assert EventType.XP_GRANTED in event_types
    assert EventType.GOLD_GRANTED in event_types
