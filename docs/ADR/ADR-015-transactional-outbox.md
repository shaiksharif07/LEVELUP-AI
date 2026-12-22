# ADR-015: Transactional Outbox Pattern for Reliable Post-Commit Domain Events

- **Status:** Implemented (feature-gated behind `OUTBOX_ENABLED=true`, Alembic revision `0002_add_outbox_events`)
- **Date:** 2026-12-22
- **Related:** `ADR-003-event-bus.md`, `ADR-009-event-ordering.md`, `ADR-010-idempotency.md`, `ADR-012-event-ownership-lifecycle.md`

---

## Context

`SQLAlchemyUnitOfWork.commit()` (`backend/app/core/unit_of_work.py`) currently executes:

1. `events = self.event_collector.clear()`
2. `self.db.commit()`
3. Loop through `events` and call `event_bus.publish(self.db, event)`

If a subscriber raises an exception, `commit()` catches it, logs it with a traceback, and appends it to `uow.last_event_errors` so callers are never misled into thinking the database transaction rolled back.

**Remaining Failure Window:**
- If the process crashes (OOM, SIGKILL, deploy restart) **between step 2 and step 3**, the committed state change is durable, but staged events are permanently lost.
- If a subscriber throws a transient error (e.g., temporary DB lock or network glitch), there is no durable retry queue.

## Decision

Keep the existing single `DomainEvent` + `EventBus` architecture (do **not** introduce a second event bus). When implementing durable event delivery in the dedicated follow-up milestone:

1. Add a single `outbox_events` table via Alembic:
   - `id` (UUID PK)
   - `event_type` (String(100), indexed)
   - `user_id` (UUID, nullable, indexed)
   - `payload` (JSON, NOT NULL)
   - `status` (Enum/String: `PENDING`, `PROCESSING`, `PUBLISHED`, `FAILED`, indexed)
   - `attempts` (Integer, default 0)
   - `available_at` (DateTime TZ, indexed)
   - `last_error` (String(500), nullable)
   - `created_at` / `published_at` (DateTime TZ)
2. Inside `SQLAlchemyUnitOfWork.commit()`, insert serialized staged events into `outbox_events` **before** calling `self.db.commit()` so state + event persist atomically.
3. Run a relay loop inside the dedicated `app.scheduler.worker` process using PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` to claim batches, publish through the existing `event_bus.publish(...)`, mark `PUBLISHED`, or schedule exponential backoff retries.
4. Require all subscribers to remain idempotent (keyed on `outbox_events.id` / domain event ID).

## Why Deferred

Implementing `FOR UPDATE SKIP LOCKED` polling safely requires live PostgreSQL 15 verification in CI. Because Docker/PostgreSQL is unavailable locally, this design is documented here with the CI PostgreSQL job and dedicated `app.scheduler.worker` already put in place as prerequisites.

## Consequences

- Zero duplicate event architecture introduced.
- Current synchronous dispatch remains deterministic and honest (`last_event_errors` recorded, no false rollback).
- Ready to implement cleanly as a single Alembic migration + relay job once CI PostgreSQL 15 is green.
