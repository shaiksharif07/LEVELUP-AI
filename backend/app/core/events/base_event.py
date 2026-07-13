import uuid
from typing import Any, Dict
from app.core.events.event_types import EventType


class DomainEvent:
    """
    Base domain event carrying typed core fields.
    Enforces UUID conversion for the hunter ID.
    """

    def __init__(
        self,
        event_type: EventType,
        user_id: uuid.UUID | str,
        source: str,
        data: Dict[str, Any] | None = None,
    ):
        self.event_type = event_type
        if isinstance(user_id, str):
            self.user_id = uuid.UUID(user_id)
        else:
            self.user_id = user_id
        self.source = source
        self.data = data or {}


class QuestGeneratedEvent(DomainEvent):
    """
    Typed event containing metadata for newly generated quests.
    """

    def __init__(
        self,
        user_id: uuid.UUID | str,
        quest_id: uuid.UUID,
        template_id: uuid.UUID | None,
        frequency: str,
        metadata: Dict[str, Any],
    ):
        super().__init__(
            event_type=EventType.QUEST_GENERATED,
            user_id=user_id,
            source="QuestGenerationEngine",
            data={
                "quest_id": str(quest_id),
                "template_id": str(template_id) if template_id else None,
                "frequency": frequency,
                **metadata,
            },
        )
