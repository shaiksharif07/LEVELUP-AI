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
