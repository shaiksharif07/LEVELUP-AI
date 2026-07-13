import pytest
import uuid
from datetime import datetime, timezone
from sqlalchemy import select

from app.models.user import User, Profile
from app.models.quest import QuestTemplate, QuestFrequency, QuestDomain, QuestClassification, QuestDifficulty, HunterQuest, QuestStatus
from app.engines import QuestGenerationEngine


def test_quest_generation_engine_compiles_and_generates(db_session) -> None:
    # 1. Create a user and profile
    user = User(username="test_monarch", email="monarch@levelup.ai", hashed_password="fake")
    db_session.add(user)
    db_session.flush()

    profile = Profile(
        user_id=user.id,
        level=5,
        streak=4,  # streak >= 3 awards 1.2x streak multiplier
        power_score=1000
    )
    db_session.add(profile)
    db_session.flush()

    # Seed attributes for power score queries
    from app.models.user import HunterAttribute
    for name in ["strength", "agility", "vitality", "intelligence", "perception", "discipline", "knowledge", "charisma"]:
        db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))

    # 2. Seed active QuestTemplates
    template1 = QuestTemplate(
        title="100 Daily Pushups",
        description="Strengthen your body like the Shadow Monarch.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.NORMAL,
        difficulty_score=30,
        version=1,
        is_active=True
    )
    template2 = QuestTemplate(
        title="Study Algorithms",
        description="Train your brain for elite coding capabilities.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.STUDY,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=15,
        version=1,
        is_active=True
    )
    db_session.add(template1)
    db_session.add(template2)
    db_session.commit()

    # 3. Instantiate Engine and generate Daily Quests
    engine = QuestGenerationEngine()
    quests = engine.generate_quests_for_hunter(db_session, user.id, QuestFrequency.DAILY)
    db_session.commit()

    assert len(quests) == 2
    titles = [q.quest.title for q in quests]
    assert "100 Daily Pushups" in titles
    assert "Study Algorithms" in titles
    assert quests[0].status == QuestStatus.ACCEPTED
    
    # Verify reward scaling:
    # Level 5, Streak 4 (1.2x multiplier)
    # Base XP = 100
    # Scaled XP = 100 * (1 + (5 - 1) * 0.1) * 1.2 = 100 * 1.4 * 1.2 = 168 XP
    rewards_stmt = select(HunterQuest).where(HunterQuest.hunter_id == user.id)
    generated_hqs = db_session.execute(rewards_stmt).scalars().all()
    assert len(generated_hqs) == 2
    
    for hq in generated_hqs:
        # Check that we assigned scaled rewards
        xp_rewards = [r.value for r in hq.quest.rewards if r.reward_type == "xp"]
        assert 168 in xp_rewards

    # 4. Idempotency Check: Running generation again today should NOT generate duplicate quests
    quests_dup = engine.generate_quests_for_hunter(db_session, user.id, QuestFrequency.DAILY)
    assert len(quests_dup) == 2  # Returns the same 2 quests
