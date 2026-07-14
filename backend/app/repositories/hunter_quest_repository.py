import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.quest import HunterQuest, Quest, QuestFrequency, QuestStatus
from app.models.user import Profile
from app.schemas.quest import PaginationParams, QuestFilter


class HunterQuestRepository(ABC):
    @abstractmethod
    def get_by_id(self, db: Session, id: uuid.UUID) -> Optional[HunterQuest]:  # pragma: no cover
        pass

    @abstractmethod
    def get_by_quest_id(
        self, db: Session, quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:  # pragma: no cover
        pass

    @abstractmethod
    def list_active(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        filters: QuestFilter,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:  # pragma: no cover
        pass

    @abstractmethod
    def get_history(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:  # pragma: no cover
        pass

    @abstractmethod
    def save(self, db: Session, hunter_quest: HunterQuest) -> HunterQuest:  # pragma: no cover
        pass

    @abstractmethod
    def get_stats(self, db: Session, hunter_id: uuid.UUID) -> dict:  # pragma: no cover
        pass


class SQLAlchemyHunterQuestRepository(HunterQuestRepository):
    def get_by_id(self, db: Session, id: uuid.UUID) -> Optional[HunterQuest]:
        return db.get(HunterQuest, id)

    def get_by_quest_id(
        self, db: Session, quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:
        stmt = select(HunterQuest).where(HunterQuest.quest_id == quest_id)
        return db.execute(stmt).scalars().first()

    def list_active(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        filters: QuestFilter,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:
        # Build base query
        query = (
            select(HunterQuest).join(Quest).where(HunterQuest.hunter_id == hunter_id)
        )

        # Apply filters
        if filters.status:
            query = query.where(HunterQuest.status == filters.status)
        else:
            query = query.where(
                HunterQuest.status.in_(
                    [
                        QuestStatus.AVAILABLE,
                        QuestStatus.ACCEPTED,
                        QuestStatus.IN_PROGRESS,
                        QuestStatus.COMPLETED,
                        QuestStatus.VERIFIED,
                    ]
                )
            )

        if filters.frequency:
            query = query.where(Quest.frequency == filters.frequency)
        if filters.domain:
            query = query.where(Quest.domain == filters.domain)
        if filters.difficulty:
            query = query.where(Quest.difficulty == filters.difficulty)

        # Created ranges (based on accepted_at or created_at)
        if filters.created_after:
            query = query.where(HunterQuest.accepted_at >= filters.created_after)
        if filters.created_before:
            query = query.where(HunterQuest.accepted_at <= filters.created_before)

        if filters.search:
            search_str = f"%{filters.search}%"
            query = query.where(
                or_(
                    Quest.title.ilike(search_str),
                    Quest.description.ilike(search_str),
                )
            )

        # Get total count first
        count_query = select(func.count()).select_from(query.subquery())
        total_count = db.execute(count_query).scalar_one()

        # Apply sorting
        order_col = HunterQuest.accepted_at
        if pagination.sort == "title":
            order_col = Quest.title
        elif pagination.sort == "status":
            order_col = HunterQuest.status

        if pagination.order == "desc":
            query = query.order_by(order_col.desc())
        else:
            query = query.order_by(order_col.asc())

        # Apply pagination
        offset = (pagination.page - 1) * pagination.page_size
        query = query.offset(offset).limit(pagination.page_size)

        results = db.execute(query).scalars().all()
        return list(results), total_count

    def get_history(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:
        query = (
            select(HunterQuest)
            .join(Quest)
            .where(
                HunterQuest.hunter_id == hunter_id,
                HunterQuest.status.in_(
                    [
                        QuestStatus.REWARDED,
                        QuestStatus.ARCHIVED,
                        QuestStatus.FAILED,
                    ]
                ),
            )
        )

        # Get total count
        count_query = select(func.count()).select_from(query.subquery())
        total_count = db.execute(count_query).scalar_one()

        # Apply sorting
        order_col = HunterQuest.completed_at
        if pagination.sort == "title":
            order_col = Quest.title
        elif pagination.sort == "status":
            order_col = HunterQuest.status

        if pagination.order == "desc":
            query = query.order_by(order_col.desc())
        else:
            query = query.order_by(order_col.asc())

        # Apply pagination
        offset = (pagination.page - 1) * pagination.page_size
        query = query.offset(offset).limit(pagination.page_size)

        results = db.execute(query).scalars().all()
        return list(results), total_count

    def save(self, db: Session, hunter_quest: HunterQuest) -> HunterQuest:
        db.add(hunter_quest)
        db.flush()
        return hunter_quest

    def get_stats(self, db: Session, hunter_id: uuid.UUID) -> dict:
        # 1. Active daily quests count
        stmt_daily = (
            select(func.count(HunterQuest.id))
            .join(Quest)
            .where(
                HunterQuest.hunter_id == hunter_id,
                Quest.frequency == QuestFrequency.DAILY,
                HunterQuest.status.in_(
                    [
                        QuestStatus.AVAILABLE,
                        QuestStatus.ACCEPTED,
                        QuestStatus.IN_PROGRESS,
                        QuestStatus.COMPLETED,
                        QuestStatus.VERIFIED,
                    ]
                ),
            )
        )
        active_daily_count = db.execute(stmt_daily).scalar_one()

        # 2. Completed today
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        stmt_today = select(func.count(HunterQuest.id)).where(
            HunterQuest.hunter_id == hunter_id,
            HunterQuest.status.in_([QuestStatus.REWARDED, QuestStatus.ARCHIVED]),
            HunterQuest.completed_at >= today_start,
        )
        completed_today = db.execute(stmt_today).scalar_one()

        # 3. Weekly total
        week_start = datetime.now(timezone.utc) - timedelta(days=7)
        stmt_weekly = select(func.count(HunterQuest.id)).where(
            HunterQuest.hunter_id == hunter_id,
            HunterQuest.status.in_([QuestStatus.REWARDED, QuestStatus.ARCHIVED]),
            HunterQuest.completed_at >= week_start,
        )
        weekly_total = db.execute(stmt_weekly).scalar_one()

        # 4. Active penalty count
        stmt_penalty = (
            select(func.count(HunterQuest.id))
            .join(Quest)
            .where(
                HunterQuest.hunter_id == hunter_id,
                Quest.title.ilike("Penalty%"),
                HunterQuest.status.in_(
                    [
                        QuestStatus.AVAILABLE,
                        QuestStatus.ACCEPTED,
                        QuestStatus.IN_PROGRESS,
                        QuestStatus.COMPLETED,
                        QuestStatus.VERIFIED,
                    ]
                ),
            )
        )
        active_penalty_count = db.execute(stmt_penalty).scalar_one()

        # 5. Streak from profile
        profile = db.get(Profile, hunter_id)
        streak = profile.streak if profile else 0

        return {
            "active_daily_count": active_daily_count,
            "completed_today": completed_today,
            "weekly_total": weekly_total,
            "active_penalty_count": active_penalty_count,
            "streak": streak,
        }
