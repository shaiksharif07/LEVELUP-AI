import uuid
from abc import ABC, abstractmethod
from typing import Optional

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.quest import Quest


class QuestTemplateRepository(ABC):
    @abstractmethod
    def get_by_id(
        self, uow: AbstractUnitOfWork, id: uuid.UUID
    ) -> Optional[Quest]:  # pragma: no cover
        pass


class SQLAlchemyQuestTemplateRepository(QuestTemplateRepository):
    def get_by_id(self, uow: AbstractUnitOfWork, id: uuid.UUID) -> Optional[Quest]:
        return uow.db.get(Quest, id)
