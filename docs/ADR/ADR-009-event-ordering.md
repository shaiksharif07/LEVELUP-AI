# ADR-009: event-ordering

## Status
Approved

## Context
Publishing domain events (e.g., `QuestCompletedEvent`, `QuestRewardedEvent`) during active database transactions can create severe race conditions and data inconsistencies. If an event is published and a subscriber immediately processes it or schedules a downstream task (e.g. via Celery or an external API call), but the parent database transaction subsequently fails to commit and rolls back, the system enters an inconsistent state (e.g. user gains XP or receives an email for a quest whose completion was rolled back).

## Decision
All domain events must only be dispatched/published after the database transaction is successfully committed to the database.
- We must avoid publishing events before persistence succeeds.
- We require application layer services or endpoint coordinators to structure transactions cleanly:
  1. Initialize database session and execute engine logic (state changes are saved to memory/flushed).
  2. Commit the transaction to the database (`db.commit()`).
  3. Emit and publish the events on the event bus only after step 2 succeeds.
- For more advanced scenarios in future phases, the transaction system can employ the **Outbox Pattern** or hook into SQLAlchemy’s `after_commit` transaction event listener to automate deferred publication.

## Consequences
- **Transaction Safety**: Bypasses any ghost events or phantom changes resulting from transaction rollbacks.
- **Reliable Downstream Processing**: Subscribers can query the database for the event's source entities and be guaranteed that they exist and match the persisted state.
- **Explicit Flow**: Promotes a clear architectural separation between data mutation (within transaction boundary) and side-effects/notifications (outside transaction boundary).
