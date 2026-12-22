import logging
from typing import Any, Callable, Dict, List

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class DomainEvent:
    """
    Represents a domain event within the LEVELUP AI application.
    Enables loose coupling and extensibility for activities like Workouts, Study,
    Finance tracking, Habits, etc.
    """

    def __init__(self, event_type: str, user_id: str, data: Dict[str, Any] | None = None):
        self.event_type = event_type
        self.user_id = user_id
        self.data = data or {}


# Event handler signature: accepts the database session and the event.
EventHandler = Callable[[Session, DomainEvent], None]


class EventBus:
    """
    A simple, synchronous in-memory Event Bus for dispatching Domain Events.
    Maintains database transaction context across event handlers.
    """

    def __init__(self):
        self._handlers: Dict[str, List[EventHandler]] = {}

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """
        Registers an event handler for a specific event type.
        """
        if event_type not in self._handlers:
            self._handlers[event_type] = []
        self._handlers[event_type].append(handler)
        logger.info(f"Subscribed handler {handler.__name__} to event: {event_type}")

    def publish(self, db: Session, event: DomainEvent) -> None:
        """
        Publishes a domain event, executing all registered handlers in sequence.
        Propagates errors to support transaction rollback on failure.
        """
        logger.info(f"Publishing domain event: '{event.event_type}' for user: {event.user_id}")
        handlers = self._handlers.get(event.event_type, [])
        for handler in handlers:
            try:
                handler(db, event)
            except Exception as e:
                logger.error(
                    f"Error running handler {handler.__name__} for event '{event.event_type}': {str(e)}"
                )
                raise e


# Singleton instance of EventBus
event_bus = EventBus()
