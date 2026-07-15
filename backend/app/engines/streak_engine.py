import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import List

from sqlalchemy import select

from app.core.events import QuestGeneratedEvent
from app.core.events.base_event import DomainEvent
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.quest import (
    HunterQuest,
    Quest,
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestSource,
    QuestStatus,
    QuestTemplate,
)
from app.models.user import DailyProgress
from app.repositories.daily_progress_repository import DailyProgressRepository
from app.repositories.profile_repository import ProfileRepository

logger = logging.getLogger(__name__)


@dataclass
class StreakBatchResult:
    processed_count: int
    streaks_incremented: int
    streaks_broken: int
    events: List[DomainEvent] = field(default_factory=list)


class StreakEngine:
    def __init__(
        self,
        profile_repo: ProfileRepository,
        daily_progress_repo: DailyProgressRepository,
    ):
        self.profile_repo = profile_repo
        self.daily_progress_repo = daily_progress_repo

    def process_daily_streaks(
        self,
        uow: AbstractUnitOfWork,
        target_date: date,
        started_at: datetime,
        daily_quests: List[HunterQuest],
    ) -> StreakBatchResult:
        profiles = self.profile_repo.list_all(uow)

        # Group quests by hunter_id
        quests_by_user = {}
        for hq in daily_quests:
            quests_by_user.setdefault(hq.hunter_id, []).append(hq)

        streaks_incremented = 0
        streaks_broken = 0
        events: List[DomainEvent] = []

        for profile in profiles:
            user_id = profile.user_id
            if user_id in quests_by_user:
                user_quests = quests_by_user[user_id]
                # Check if all daily quests were completed (REWARDED or ARCHIVED)
                all_completed = len(user_quests) > 0 and all(
                    q.status in [QuestStatus.REWARDED, QuestStatus.ARCHIVED]
                    for q in user_quests
                )

                if all_completed:
                    profile.streak += 1
                    self.profile_repo.save(uow, profile)

                    progress = DailyProgress(
                        user_id=user_id,
                        date=target_date,
                        streak_count=profile.streak,
                        is_completed=True,
                        created_at=started_at,
                    )
                    self.daily_progress_repo.save(uow, progress)
                    streaks_incremented += 1
                else:
                    profile.streak = 0
                    self.profile_repo.save(uow, profile)

                    progress = DailyProgress(
                        user_id=user_id,
                        date=target_date,
                        streak_count=0,
                        is_completed=False,
                        created_at=started_at,
                    )
                    self.daily_progress_repo.save(uow, progress)
                    streaks_broken += 1

                    # Trigger Penalty Quest
                    penalty_quest, generated_event = self._trigger_penalty_quest(
                        uow, user_id, started_at
                    )
                    events.append(generated_event)

        return StreakBatchResult(
            processed_count=len(profiles),
            streaks_incremented=streaks_incremented,
            streaks_broken=streaks_broken,
            events=events,
        )

    def _get_or_create_penalty_template(self, uow: AbstractUnitOfWork) -> QuestTemplate:
        stmt = select(QuestTemplate).where(
            QuestTemplate.title == "Penalty Quest: Survival Run"
        )
        template = uow.db.execute(stmt).scalars().first()
        if not template:
            template = QuestTemplate(
                title="Penalty Quest: Survival Run",
                description="Complete the survival cardio challenge to escape the penalty zone.",
                frequency=QuestFrequency.NONE,
                domain=QuestDomain.FITNESS,
                classification=QuestClassification.SIDE,
                difficulty=QuestDifficulty.HARD,
                difficulty_score=80,
                is_active=True,
            )
            uow.db.add(template)
            uow.db.flush()
        return template

    def _trigger_penalty_quest(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, started_at: datetime
    ) -> tuple[HunterQuest, DomainEvent]:
        template = self._get_or_create_penalty_template(uow)

        # 1. Create Quest
        quest = Quest(
            template_id=template.id,
            title=template.title,
            description=template.description,
            frequency=template.frequency,
            domain=template.domain,
            classification=template.classification,
            difficulty=template.difficulty,
            difficulty_score=template.difficulty_score,
            quest_source=QuestSource.SYSTEM,
            generated_by="DailyResetService",
            generated_at=started_at,
        )
        uow.db.add(quest)
        uow.db.flush()

        # 2. Create HunterQuest
        hq = HunterQuest(
            hunter_id=user_id,
            quest_id=quest.id,
            status=QuestStatus.ACCEPTED,
            current_progress=0,
            target_progress=10000,  # 10km run
            completion_percentage=0.0,
            accepted_at=started_at,
            expires_at=started_at + timedelta(hours=4),  # 4-hour countdown
            last_updated=started_at,
        )
        uow.db.add(hq)
        uow.db.flush()

        # 3. Create QuestGeneratedEvent
        event = QuestGeneratedEvent(
            user_id=user_id,
            quest_id=quest.id,
            template_id=template.id,
            frequency=template.frequency.value,
            metadata={
                "difficulty_score": template.difficulty_score,
                "selection_policy": "penalty_reset",
                "reward_multiplier": 1.0,
            },
        )
        return hq, event
