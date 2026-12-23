"""Sprint 7 Module 3.1 tests: mutation consolidation, rollback atomicity, and ledger retention."""

import re
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.reward_engine import (
    GoldHandler,
    RewardCommand,
    RewardHandlerContext,
    RewardResult,
    RewardSource,
    RewardType,
    award_gold,
)
from app.models.achievement import AchievementCategory, AchievementModel
from app.models.economy import GoldLedgerEntry, GoldTransactionType
from app.models.user import Profile, User
from app.repositories.achievement_repository import SQLAlchemyAchievementRepository
from app.services.achievement_service import AchievementService


def _make_hunter(db: Session, gold: int = 100) -> User:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"m31_{suffix}",
        email=f"m31_{suffix}@levelup.ai",
        hashed_password="hashed_password",
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=5, power_score=100, gold=gold))
    db.commit()
    db.refresh(user)
    return user


def test_reward_engine_gold_writes_ledger_and_prevents_duplicate_quest_credit(
    db_session: Session,
):
    user = _make_hunter(db_session, gold=100)
    quest_id = uuid.uuid4()
    handler = GoldHandler()

    ctx1 = RewardHandlerContext(
        db=db_session,
        user_id=user.id,
        source=RewardSource.QUEST,
        result=RewardResult(success=True),
        quest_id=quest_id,
    )
    cmd = RewardCommand(reward_type=RewardType.GOLD, value=75)
    handler.handle(ctx1, cmd)
    db_session.commit()

    # Replaying the exact same quest reward context must NOT double-credit gold
    ctx2 = RewardHandlerContext(
        db=db_session,
        user_id=user.id,
        source=RewardSource.QUEST,
        result=RewardResult(success=True),
        quest_id=quest_id,
    )
    handler.handle(ctx2, cmd)
    db_session.commit()

    profile = db_session.execute(select(Profile).where(Profile.user_id == user.id)).scalar_one()
    assert profile.gold == 175
    entries = db_session.execute(
        select(GoldLedgerEntry).where(GoldLedgerEntry.user_id == user.id)
    ).scalars().all()
    assert len(entries) == 1
    assert entries[0].amount == 75
    assert entries[0].reference_type == "quest"
    assert entries[0].reference_id == str(quest_id)
    assert entries[0].transaction_type == GoldTransactionType.CREDIT


def test_reward_engine_rollback_leaves_no_partial_ledger_entry(db_session: Session):
    user = _make_hunter(db_session, gold=100)
    award_gold(db_session, user.id, 60, reason="rollback_test")
    db_session.rollback()

    profile = db_session.execute(select(Profile).where(Profile.user_id == user.id)).scalar_one()
    assert profile.gold == 100
    entries = db_session.execute(
        select(GoldLedgerEntry).where(GoldLedgerEntry.user_id == user.id)
    ).scalars().all()
    assert entries == []


def test_achievement_reward_writes_ledger_and_rolls_back_atomically(db_session: Session):
    user = _make_hunter(db_session, gold=50)
    ach = AchievementModel(
        name=f"Gold Achiever {uuid.uuid4().hex[:6]}",
        description="Earn gold",
        category=AchievementCategory.QUEST,
        target_threshold=1,
        xp_reward=100,
        gold_reward=120,
    )
    db_session.add(ach)
    db_session.commit()
    db_session.refresh(ach)

    svc = AchievementService(SQLAlchemyAchievementRepository())

    # Simulate failure right after credit -> whole achievement tx rolls back
    with patch.object(
        svc.achievement_repository,
        "save_hunter_progress",
        side_effect=RuntimeError("ach save boom"),
    ):
        with pytest.raises(RuntimeError, match="ach save boom"):
            svc.track_achievement_progress(
                SQLAlchemyUnitOfWork(db_session), user.id, ach.id, increment_by=1
            )

    db_session.expire_all()
    assert db_session.execute(select(Profile).where(Profile.user_id == user.id)).scalar_one().gold == 50
    assert db_session.execute(select(GoldLedgerEntry)).scalars().all() == []

    # Valid unlock writes ledger entry and updates gold atomically
    svc.track_achievement_progress(
        SQLAlchemyUnitOfWork(db_session), user.id, ach.id, increment_by=1
    )
    db_session.expire_all()
    assert db_session.execute(select(Profile).where(Profile.user_id == user.id)).scalar_one().gold == 170
    entries = db_session.execute(
        select(GoldLedgerEntry).where(GoldLedgerEntry.user_id == user.id)
    ).scalars().all()
    assert len(entries) == 1
    assert entries[0].reason == "achievement_unlocked"
    assert entries[0].reference_type == "achievement"
    assert entries[0].reference_id == str(ach.id)


def test_gold_ledger_retained_with_null_user_id_on_account_delete(tmp_path: Path):
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.core.database import Base

    db_url = f"sqlite:///{(tmp_path / 'ledger_fk.db').as_posix()}"
    eng = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _enable_sqlite_fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(eng)
    sf = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    with sf() as db:
        user = _make_hunter(db, gold=100)
        award_gold(db, user.id, 40, reason="retention_check")
        db.commit()
        user_id = user.id
        entry_id = db.execute(
            select(GoldLedgerEntry.id).where(GoldLedgerEntry.user_id == user_id)
        ).scalar_one()

    with sf() as db:
        u = db.get(User, user_id)
        assert u is not None
        db.delete(u)
        db.commit()

    with sf() as db:
        retained = db.get(GoldLedgerEntry, entry_id)
        assert retained is not None
        assert retained.user_id is None
        assert retained.amount == 40
        assert retained.reason == "retention_check"
    eng.dispose()


def test_zero_direct_profile_gold_mutations_outside_economy_repository():
    """Guardrail ensuring all Profile.gold mutations remain centralized in EconomyRepository."""
    app_dir = Path(__file__).resolve().parent.parent / "app"
    pattern = re.compile(r"profile\.gold\s*(\+=|-=|=[^=])")
    violations: list[str] = []
    for py_file in app_dir.rglob("*.py"):
        if py_file.name == "economy_repository.py":
            continue
        text = py_file.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if pattern.search(line):
                violations.append(f"{py_file.relative_to(app_dir)}:{lineno}: {line.strip()}")
    assert violations == [], f"Unauthorized direct gold mutations found: {violations}"
