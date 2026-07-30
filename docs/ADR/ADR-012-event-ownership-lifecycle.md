# ADR 012: Strict Aggregate Ownership in Event-Driven Architecture

## Status
Accepted

## Context
In earlier event-driven implementations, background subscribers (such as `dungeon_subscriber.py`) directly mutated aggregate entities in the database (e.g. updating `DungeonRaid.status` to `REWARDED`). This violated aggregate ownership boundaries by mixing side-effect processing with aggregate lifecycle state management.

## Decision
We enforce strict aggregate state ownership across all domain event workflows:
1. **Side-Effect Only Subscribers**: Event subscribers are restricted strictly to read-only side effects:
   - User notifications (`notification_subscriber`)
   - Audit logging (`audit_subscriber`)
   - Timeline entries (`timeline_subscriber`)
   - Analytics / Metrics
2. **Lifecycle Services for Aggregate Mutations**:
   - Aggregate state transitions (e.g. `DungeonRaid.status -> REWARDED`) are handled exclusively by the owning context's lifecycle service (`DungeonLifecycleService`) responding to `RewardsGrantedEvent`.
   - Domain engines calculate rewards and emit `RewardsGrantedEvent`, which triggers aggregate lifecycle updates inside the owning bounded context.

## Consequences
- Bounded context encapsulation is strictly preserved.
- Event subscribers are decoupled from database persistence of other domain aggregates.
- System maintainability and auditability are dramatically improved.
