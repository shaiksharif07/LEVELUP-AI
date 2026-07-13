# ADR-003: event-bus

## Status
Approved

## Context
Features like level-up progress, rank shifts, milestone achievements, and analytic tracking must trigger when a user registers activity. Directly linking all these modules to the quest or workout routers violates loose coupling.

## Decision
We implemented a transaction-safe, synchronous `EventBus` registering subscribers that handle isolated tasks:
- **`xp_subscriber`**: Updates XP and evaluates level-ups.
- **`rank_subscriber`**: Updates Power Score and evaluates rank shifts.
- **`achievement_subscriber`**: Runs rules-based unlock evaluations.
- **`notification_subscriber`**: Generates user notification logs.
- **`timeline_subscriber`**: Compiles history feed entries.
- **`audit_subscriber`**: Logs events for security tracking.

## Consequences
- Zero-coupling between activity triggers and reward results.
- Easy to hook new modules (e.g. sleep tracker) by publishing events.
- Synchronous database transaction propagation guarantees data integrity.
