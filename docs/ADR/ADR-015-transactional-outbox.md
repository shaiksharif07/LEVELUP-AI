# ADR-015: Transactional Outbox Pattern for Reliable Post-Commit Domain Events

- **Status:** Implemented (feature-gated behind `OUTBOX_ENABLED=true`, Alembic revisions `0002_add_outbox_events` and `0003_add_outbox_lease_fields`)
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

## Lease Recovery & Fencing (`0003_add_outbox_lease_fields`)

To recover safely if a relay worker crashes or hangs after claiming a row (`status = PROCESSING`):

- `outbox_events` carries `locked_by` (`String(100)`), `locked_at` (`DateTime(timezone=True)`), and `lease_expires_at` (`DateTime(timezone=True)`, composite index `(status, lease_expires_at)`).
- Every claim records a unique worker ID and `lease_expires_at = now + outbox_lease_seconds` (default `60s`).
- Before claiming new `PENDING` rows, `OutboxRelayService.process_batch()` runs `OutboxRepository.reap_expired_leases()` using `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL:
  - Active leases (`lease_expires_at > now`) and `PUBLISHED` rows are never touched.
  - Expired leases with `attempts < max_attempts` clear lease metadata, move back to `PENDING`, and schedule exponential backoff (`available_at = now + backoff`).
  - Expired leases with `attempts >= max_attempts` clear lease metadata and transition permanently to `FAILED`.
- Publish and retry/failure updates are fenced with `WHERE id = :id AND status = 'PROCESSING' AND locked_by = :worker_id`, preventing a slow worker from overwriting state after another worker has reclaimed an expired lease.

## Why Deferred *(Resolved)*

Live PostgreSQL 15 CI verification passed on run `51126610410` (commit `a9c2c3258db1c6293297be04a50061d857ee8cf8`), including Alembic `0001 -> 0002 -> base -> head` and `FOR UPDATE SKIP LOCKED` concurrency testing. `OUTBOX_ENABLED` remains `false` by default until explicitly enabled per deployment.

## Consequences

- Zero duplicate event architecture introduced.
- Current synchronous dispatch remains deterministic and honest (`last_event_errors` recorded, no false rollback).
- Ready to implement cleanly as a single Alembic migration + relay job once CI PostgreSQL 15 is green.
