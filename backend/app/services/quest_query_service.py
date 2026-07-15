import uuid
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.quest import HunterQuest
from app.repositories.hunter_quest_repository import HunterQuestRepository
from app.schemas.quest import PaginationParams, QuestFilter


class QuestQueryService:
    def __init__(self, hunter_quest_repository: HunterQuestRepository):
        self.hunter_quest_repository = hunter_quest_repository

    def list_active_quests(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        filters: QuestFilter,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:
        uow = SQLAlchemyUnitOfWork(db)
        return self.hunter_quest_repository.list_active(
            uow, hunter_id, filters, pagination
        )

    def get_quest_by_id(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        hunter_quest_id: uuid.UUID,
    ) -> Optional[HunterQuest]:
        uow = SQLAlchemyUnitOfWork(db)
        hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
        if hq and hq.hunter_id == hunter_id:
            return hq
        return None

    def get_quest_history(
        self,
        db: Session,
        hunter_id: uuid.UUID,
        pagination: PaginationParams,
    ) -> Tuple[List[HunterQuest], int]:
        uow = SQLAlchemyUnitOfWork(db)
        return self.hunter_quest_repository.get_history(uow, hunter_id, pagination)

    def get_quest_dashboard(
        self,
        db: Session,
        hunter_id: uuid.UUID,
    ) -> dict:
        uow = SQLAlchemyUnitOfWork(db)
        return self.hunter_quest_repository.get_stats(uow, hunter_id)
