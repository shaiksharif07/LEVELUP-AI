"""Unit of Work context manager integrating database transaction boundaries and post-commit event dispatch."""

import logging
from abc import ABC, abstractmethod
from typing import Any, List

from sqlalchemy.orm import Session

from app.core.events.event_bus import event_bus
from app.core.shared.events.domain_event_collector import DomainEventCollector

logger = logging.getLogger(__name__)


class AbstractUnitOfWork(ABC):
    """Abstract Unit of Work context manager interface."""

    db: Session
    event_collector: DomainEventCollector

    @abstractmethod
    def __enter__(self) -> "AbstractUnitOfWork":
        pass

    @abstractmethod
    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    @abstractmethod
    def commit(self) -> None:
        pass

    @abstractmethod
    def rollback(self) -> None:
        pass

    def collect_event(self, event: Any) -> None:
        """Stage a single domain event for post-commit dispatching."""
        self.event_collector.collect(event)

    def collect_events(self, events: List[Any]) -> None:
        """Stage multiple domain events for post-commit dispatching."""
        self.event_collector.collect_many(events)


class UnitOfWork(AbstractUnitOfWork):
    """
    Standard SQLAlchemy Unit of Work implementation enforcing atomic transaction
    commits and post-commit event dispatching to subscribers.
    """

    def __init__(self, db: Session, event_collector: DomainEventCollector | None = None) -> None:
        self.db = db
        self.event_collector = event_collector or DomainEventCollector()
        self._staged_events: List[Any] = []

    def __enter__(self) -> "UnitOfWork":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type:
            self.rollback()
        else:
            self.commit()

    def commit(self) -> None:
        """Commit transaction and publish staged events post-commit."""
        events = self.event_collector.clear()
        self.db.commit()
        logger.debug("Database transaction committed successfully.")

        # Post-commit event publishing
        for event in events:
            try:
                event_bus.publish(self.db, event)
            except Exception as e:
                logger.error(f"Error publishing post-commit event {type(event).__name__}: {str(e)}")

    def rollback(self) -> None:
        """Rollback database transaction and clear staged events."""
        self.event_collector.clear()
        self.db.rollback()
        logger.debug("Database transaction rolled back.")
