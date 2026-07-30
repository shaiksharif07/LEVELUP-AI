"""Domain event collector for staging events during transaction boundaries."""

from typing import Any, List


class DomainEventCollector:
    """Collects and stages domain events generated during engine and service execution."""

    def __init__(self) -> None:
        self._events: List[Any] = []

    def collect(self, event: Any) -> None:
        """Stage a single domain event."""
        if event is not None:
            self._events.append(event)

    def collect_many(self, events: List[Any]) -> None:
        """Stage a list of domain events."""
        for event in events:
            self.collect(event)

    def clear(self) -> List[Any]:
        """Clear and return staged domain events."""
        events = list(self._events)
        self._events.clear()
        return events

    @property
    def events(self) -> List[Any]:
        """Return a copy of currently staged domain events."""
        return list(self._events)
