import uuid
from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional, Tuple

from sqlalchemy import func, or_, select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.quest import HunterQuest, Quest, QuestFrequency, QuestStatus
from app.models.user import Profile
from app.schemas.quest import PaginationParams, QuestFilter


class HunterQuestRepository(ABC):
    @abstractmethod
    def get_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[HunterQuest]:  # pragma: no cover
        pass

    @abstractmethod
    def get_by_quest_id(
        self, uow: AbstractUnitOfWork, quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:  # pragma: no cover
        pass

    @abstractmethod
    def list_active(
        self,
        uow: AbstractUnitOfWork,
        hunter_id: uuid.UUID,
        filters: QuestFilter,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:  # pragma: no cover
        pass

    @abstractmethod
    def get_history(
        self,
        uow: AbstractUnitOfWork,
        hunter_id: uuid.UUID,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:  # pragma: no cover
        pass

    @abstractmethod
    def save(
        self, uow: AbstractUnitOfWork, hunter_quest: HunterQuest
    ) -> HunterQuest:  # pragma: no cover
        pass

    @abstractmethod
    def get_stats(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID
    ) -> dict:  # pragma: no cover
        pass

    @abstractmethod
    def find_expired_active_quests(
        self, uow: AbstractUnitOfWork, expiration_threshold: datetime
    ) -> List[HunterQuest]:  # pragma: no cover
        pass

    @abstractmethod
    def find_daily_quests_by_date(
        self, uow: AbstractUnitOfWork, target_date: date
    ) -> List[HunterQuest]:  # pragma: no cover
        pass

    @abstractmethod
    def find_archive_candidates(
        self, uow: AbstractUnitOfWork, archive_threshold: datetime
    ) -> List[HunterQuest]:  # pragma: no cover
        pass


class SQLAlchemyHunterQuestRepository(HunterQuestRepository):
    def get_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[HunterQuest]:
        return uow.db.get(HunterQuest, id)

    def get_by_quest_id(
        self, uow: AbstractUnitOfWork, quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:
        stmt = select(HunterQuest).where(HunterQuest.quest_id == quest_id)
        return uow.db.execute(stmt).scalars().first()

    def list_active(
        self,
        uow: AbstractUnitOfWork,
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
        total_count = uow.db.execute(count_query).scalar_one()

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

        results = uow.db.execute(query).scalars().all()
        return list(results), total_count

    def get_history(
        self,
        uow: AbstractUnitOfWork,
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
        total_count = uow.db.execute(count_query).scalar_one()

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

        results = uow.db.execute(query).scalars().all()
        return list(results), total_count

    def save(self, uow: AbstractUnitOfWork, hunter_quest: HunterQuest) -> HunterQuest:
        uow.db.add(hunter_quest)
        uow.db.flush()
        return hunter_quest

    def get_stats(self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID) -> dict:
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
        active_daily_count = uow.db.execute(stmt_daily).scalar_one()

        # 2. Completed today
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        stmt_today = select(func.count(HunterQuest.id)).where(
            HunterQuest.hunter_id == hunter_id,
            HunterQuest.status.in_([QuestStatus.REWARDED, QuestStatus.ARCHIVED]),
            HunterQuest.completed_at >= today_start,
        )
        completed_today = uow.db.execute(stmt_today).scalar_one()

        # 3. Weekly total
        week_start = datetime.now(timezone.utc) - timedelta(days=7)
        stmt_weekly = select(func.count(HunterQuest.id)).where(
            HunterQuest.hunter_id == hunter_id,
            HunterQuest.status.in_([QuestStatus.REWARDED, QuestStatus.ARCHIVED]),
            HunterQuest.completed_at >= week_start,
        )
        weekly_total = uow.db.execute(stmt_weekly).scalar_one()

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
        active_penalty_count = uow.db.execute(stmt_penalty).scalar_one()

        # 5. Streak from profile
        profile = uow.db.get(Profile, hunter_id)
        streak = profile.streak if profile else 0

        return {
            "active_daily_count": active_daily_count,
            "completed_today": completed_today,
            "weekly_total": weekly_total,
            "active_penalty_count": active_penalty_count,
            "streak": streak,
        }

    def find_expired_active_quests(
        self, uow: AbstractUnitOfWork, expiration_threshold: datetime
    ) -> List[HunterQuest]:
        stmt = select(HunterQuest).where(
            HunterQuest.status.in_(
                [
                    QuestStatus.AVAILABLE,
                    QuestStatus.ACCEPTED,
                    QuestStatus.IN_PROGRESS,
                    QuestStatus.COMPLETED,
                    QuestStatus.VERIFIED,
                ]
            ),
            HunterQuest.expires_at.is_not(None),
            HunterQuest.expires_at <= expiration_threshold,
        )
        return list(uow.db.execute(stmt).scalars().all())

    def find_archive_candidates(
        self, uow: AbstractUnitOfWork, archive_threshold: datetime
    ) -> List[HunterQuest]:
        stmt = select(HunterQuest).where(
            HunterQuest.status.in_(
                [
                    QuestStatus.REWARDED,
                    QuestStatus.FAILED,
                ]
            ),
            HunterQuest.last_updated <= archive_threshold,
        )
        return list(uow.db.execute(stmt).scalars().all())

    def find_daily_quests_by_date(
        self, uow: AbstractUnitOfWork, target_date: date
    ) -> List[HunterQuest]:
        from datetime import datetime, timezone
        db = uow.db
        start_dt = datetime.combine(target_date, datetime.min.time(), tzinfo=timezone.utc)
        end_dt = datetime.combine(target_date, datetime.max.time(), tzinfo=timezone.utc)
        stmt = (
            select(HunterQuest)
            .join(Quest)
            .where(
                Quest.frequency == QuestFrequency.DAILY,
                HunterQuest.accepted_at >= start_dt,
                HunterQuest.accepted_at <= end_dt,
            )
        )
        return list(db.execute(stmt).scalars().all())
