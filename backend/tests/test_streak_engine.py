from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock

from sqlalchemy import select

from app.core.events.event_types import EventType
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.streak_engine import StreakEngine
from app.models.quest import (
    HunterQuest,
    Quest,
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestStatus,
)
from app.models.user import Profile, User
from app.repositories.daily_progress_repository import SQLAlchemyDailyProgressRepository
from app.repositories.hunter_quest_repository import SQLAlchemyHunterQuestRepository
from app.repositories.profile_repository import SQLAlchemyProfileRepository
from app.services.daily_reset_service import DailyResetService


def test_streak_engine_increment_on_success(db_session):
    uow = SQLAlchemyUnitOfWork(db_session)
    profile_repo = SQLAlchemyProfileRepository()
    daily_progress_repo = SQLAlchemyDailyProgressRepository()
    streak_engine = StreakEngine(profile_repo, daily_progress_repo)

    # Setup User and Profile with initial streak = 2
    user = User(
        username="streak_winner", email="winner@levelup.ai", hashed_password="fake"
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=1, streak=2, power_score=100)
    db_session.add(profile)
    db_session.flush()

    # Yesterday's date
    yesterday = date(2026, 7, 14)
    started_at = datetime(2026, 7, 15, 0, 0, 0, tzinfo=UTC)

    # Setup a completed daily quest for yesterday
    quest = Quest(
        title="Pushups daily",
        description="Fit.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=started_at - timedelta(days=1),
    )
    db_session.add(quest)
    db_session.flush()

    hq = HunterQuest(
        hunter_id=user.id,
        quest_id=quest.id,
        status=QuestStatus.REWARDED,
        current_progress=1,
        target_progress=1,
        completion_percentage=100.0,
        accepted_at=started_at - timedelta(hours=23),
        expires_at=started_at,
    )
    db_session.add(hq)
    db_session.flush()

    result = streak_engine.process_daily_streaks(uow, yesterday, started_at, [hq])

    assert result.processed_count == 1
    assert result.streaks_incremented == 1
    assert result.streaks_broken == 0
    assert len(result.events) == 0

    # Verify profile streak is updated
    updated_profile = profile_repo.get_by_id(uow, user.id)
    assert updated_profile is not None
    assert updated_profile.streak == 3

    # Verify DailyProgress is created for yesterday
    prog = daily_progress_repo.get_by_user_and_date(uow, user.id, yesterday)
    assert prog is not None
    assert prog.is_completed is True
    assert prog.streak_count == 3


def test_streak_engine_reset_on_failure_and_penalty_quest(db_session):
    uow = SQLAlchemyUnitOfWork(db_session)
    profile_repo = SQLAlchemyProfileRepository()
    daily_progress_repo = SQLAlchemyDailyProgressRepository()
    streak_engine = StreakEngine(profile_repo, daily_progress_repo)

    # Setup User and Profile with initial streak = 5
    user = User(
        username="streak_loser", email="loser@levelup.ai", hashed_password="fake"
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=1, streak=5, power_score=100)
    db_session.add(profile)
    db_session.flush()

    yesterday = date(2026, 7, 14)
    started_at = datetime(2026, 7, 15, 0, 0, 0, tzinfo=UTC)

    # Setup a failed daily quest for yesterday (remains in ACCEPTED)
    quest = Quest(
        title="Situps daily",
        description="Fit.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=started_at - timedelta(days=1),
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
        accepted_at=started_at - timedelta(hours=23),
        expires_at=started_at,
    )
    db_session.add(hq)
    db_session.flush()

    result = streak_engine.process_daily_streaks(uow, yesterday, started_at, [hq])

    assert result.processed_count == 1
    assert result.streaks_incremented == 0
    assert result.streaks_broken == 1
    assert len(result.events) == 1
    assert result.events[0].event_type == EventType.QUEST_GENERATED

    # Verify profile streak is reset to 0
    updated_profile = profile_repo.get_by_id(uow, user.id)
    assert updated_profile is not None
    assert updated_profile.streak == 0

    # Verify DailyProgress is created for yesterday as failed
    prog = daily_progress_repo.get_by_user_and_date(uow, user.id, yesterday)
    assert prog is not None
    assert prog.is_completed is False
    assert prog.streak_count == 0

    # Verify a Penalty Quest was generated for the user
    stmt = (
        select(HunterQuest)
        .join(Quest)
        .where(
            HunterQuest.hunter_id == user.id,
            Quest.title == "Penalty Quest: Survival Run",
        )
    )
    penalty_hq = db_session.execute(stmt).scalars().first()
    assert penalty_hq is not None
    assert penalty_hq.status == QuestStatus.ACCEPTED
    assert penalty_hq.expires_at.replace(tzinfo=UTC) == started_at + timedelta(hours=4)


def test_daily_reset_service_integrates_streaks(db_session):
    uow = SQLAlchemyUnitOfWork(db_session)
    hunter_quest_repo = SQLAlchemyHunterQuestRepository()
    profile_repo = SQLAlchemyProfileRepository()
    daily_progress_repo = SQLAlchemyDailyProgressRepository()
    streak_engine = StreakEngine(profile_repo, daily_progress_repo)

    # Setup User and Profile
    user = User(
        username="integration_user",
        email="integration@levelup.ai",
        hashed_password="fake",
    )
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=1, streak=10, power_score=100)
    db_session.add(profile)
    db_session.flush()

    yesterday = date(2026, 7, 14)
    started_at = datetime(2026, 7, 15, 0, 0, 0, tzinfo=UTC)

    # Setup a completed daily quest for yesterday
    quest = Quest(
        title="Weekly reset",
        description="Fit.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        quest_source="admin",
        generated_at=started_at - timedelta(days=1),
    )
    db_session.add(quest)
    db_session.flush()

    hq = HunterQuest(
        hunter_id=user.id,
        quest_id=quest.id,
        status=QuestStatus.REWARDED,
        current_progress=1,
        target_progress=1,
        completion_percentage=100.0,
        accepted_at=started_at - timedelta(hours=23),
        expires_at=started_at,
    )
    db_session.add(hq)
    db_session.commit()

    service = DailyResetService(
        uow=uow,
        quest_generation_engine=MagicMock(),
        quest_lifecycle_engine=MagicMock(),
        timeline_service=MagicMock(),
        notification_service=MagicMock(),
        hunter_quest_repository=hunter_quest_repo,
        streak_engine=streak_engine,
    )

    result = service.run(reset_date=yesterday)

    assert result.success is True
    assert result.statistics.users_processed == 1
    assert result.statistics.streaks_updated == 1

    # Check updated streak
    updated_profile = profile_repo.get_by_id(uow, user.id)
    assert updated_profile is not None
    assert updated_profile.streak == 11
