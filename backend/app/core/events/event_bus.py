import logging
from typing import Callable, Dict, List

from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType

logger = logging.getLogger(__name__)

EventHandler = Callable[[Session, DomainEvent], None]


class EventBus:
    """
    Synchronous, transactional Event Bus for registering subscribers and
    publishing strongly-typed DomainEvents across LevelUp AI domains.
    """

    def __init__(self):
        self._handlers: Dict[str, List[EventHandler]] = {}

    def subscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """
        Subscribes a callback handler to an event category.
        """
        evt_str = str(event_type.value)
        if evt_str not in self._handlers:
            self._handlers[evt_str] = []
        if handler not in self._handlers[evt_str]:
            self._handlers[evt_str].append(handler)
            logger.info(f"Subscribed handler {handler.__name__} to event: {evt_str}")

    def publish(self, db: Session, event: DomainEvent) -> None:
        """
        Publishes a DomainEvent and forwards it to all registered subscribers.
        Error propagation supports atomic transaction rolling back.
        """
        evt_str = str(event.event_type.value)
        logger.info(f"Publishing domain event: '{evt_str}' for user: {event.user_id}")
        handlers = self._handlers.get(evt_str, [])
        for handler in handlers:
            try:
                handler(db, event)
            except Exception as e:
                logger.error(
                    f"Error running handler {handler.__name__} for event '{evt_str}': {str(e)}"
                )
                raise e


# Singleton instance of EventBus
event_bus = EventBus()
