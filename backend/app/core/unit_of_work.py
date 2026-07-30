"""SQLAlchemy Unit of Work implementation with post-commit event dispatch."""

from abc import ABC, abstractmethod
from typing import Any, List

from sqlalchemy.orm import Session

from app.core.events.event_bus import event_bus
from app.core.shared.events.domain_event_collector import DomainEventCollector


class AbstractUnitOfWork(ABC):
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

    @abstractmethod
    def flush(self) -> None:
        pass

    @abstractmethod
    def refresh(self, entity: Any) -> None:
        pass

    def collect_event(self, event: Any) -> None:
        """Stage a domain event for post-commit dispatch."""
        self.event_collector.collect(event)

    def collect_events(self, events: List[Any]) -> None:
        """Stage multiple domain events for post-commit dispatch."""
        self.event_collector.collect_many(events)


class SQLAlchemyUnitOfWork(AbstractUnitOfWork):
    def __init__(self, db: Session, event_collector: DomainEventCollector | None = None):
        self.db = db
        self.event_collector = event_collector or DomainEventCollector()

    def __enter__(self) -> "SQLAlchemyUnitOfWork":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type:
            self.rollback()
        else:
            self.commit()

    def commit(self) -> None:
        events = self.event_collector.clear()
        self.db.commit()
        for event in events:
            event_bus.publish(self.db, event)

    def rollback(self) -> None:
        self.event_collector.clear()
        self.db.rollback()

    def flush(self) -> None:
        self.db.flush()

    def refresh(self, entity: Any) -> None:
        self.db.refresh(entity)
