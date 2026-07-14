import uuid
from abc import ABC, abstractmethod
from typing import Optional

from sqlalchemy.orm import Session

from app.models.quest import Quest


class QuestTemplateRepository(ABC):
    @abstractmethod
    def get_by_id(self, db: Session, id: uuid.UUID) -> Optional[Quest]:  # pragma: no cover
        pass


class SQLAlchemyQuestTemplateRepository(QuestTemplateRepository):
    def get_by_id(self, db: Session, id: uuid.UUID) -> Optional[Quest]:
        return db.get(Quest, id)
