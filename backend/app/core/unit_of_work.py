"""Authoritative SQLAlchemy Unit of Work with predictable post-commit event dispatch."""

import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, List

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.events.event_bus import event_bus
from app.core.shared.events.domain_event_collector import DomainEventCollector

if TYPE_CHECKING:
    from app.repositories.outbox_repository import OutboxRepository

logger = logging.getLogger(__name__)


class AbstractUnitOfWork(ABC):
    db: Session
    event_collector: DomainEventCollector
    last_event_errors: List[Exception]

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
    """
    Single authoritative Unit of Work implementation for LEVELUP AI.

    Database commit always executes atomically first. Once committed, staged
    domain events are dispatched sequentially; handler errors are logged and
    recorded on ``last_event_errors`` without falsely rolling back or implying
    that the already-committed database transaction was undone.
    """

    def __init__(
        self,
        db: Session,
        event_collector: DomainEventCollector | None = None,
        use_outbox: bool | None = None,
        outbox_repository: "OutboxRepository | None" = None,
    ) -> None:
        self.db = db
        self.event_collector = event_collector or DomainEventCollector()
        self.last_event_errors: List[Exception] = []
        self.use_outbox = settings.OUTBOX_ENABLED if use_outbox is None else use_outbox
        self._outbox_repository = outbox_repository

    def __enter__(self) -> "SQLAlchemyUnitOfWork":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type:
            self.rollback()
        else:
            self.commit()

    def commit(self) -> None:
        events = self.event_collector.clear()
        self.last_event_errors = []

        if self.use_outbox and events:
            if self._outbox_repository is None:
                from app.repositories.outbox_repository import OutboxRepository

                self._outbox_repository = OutboxRepository()
            for event in events:
                self._outbox_repository.enqueue(
                    self.db,
                    event,
                    max_attempts=settings.OUTBOX_MAX_ATTEMPTS,
                )
            self.db.commit()
            return

        self.db.commit()
        for event in events:
            try:
                event_bus.publish(self.db, event)
                if isinstance(self.db, Session) and self.db.in_transaction():
                    self.db.commit()
            except Exception as exc:
                if isinstance(self.db, Session) and self.db.in_transaction():
                    self.db.rollback()
                self.last_event_errors.append(exc)
                logger.exception(
                    "Post-commit event dispatch failed for %s; database commit remains durable.",
                    type(event).__name__,
                )

    def rollback(self) -> None:
        self.event_collector.clear()
        self.last_event_errors = []
        self.db.rollback()

    def flush(self) -> None:
        self.db.flush()

    def refresh(self, entity: Any) -> None:
        self.db.refresh(entity)


# Backward-compatible alias for shared imports
UnitOfWork = SQLAlchemyUnitOfWork
