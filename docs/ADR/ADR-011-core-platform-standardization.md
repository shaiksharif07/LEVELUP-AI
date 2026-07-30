# ADR 011: Core Platform Standardization & Shared Kernel

## Status
Accepted

## Context
As LEVELUP AI grows across multiple bounded contexts (Authentication, Quests, Hunter World, Inventory, Equipment, Combat, Guilds), duplicating domain wrappers, result types, policy interfaces, transaction handling, and background job runners introduces code drift, inconsistent error reporting, and fragile state transitions.

## Decision
We establish a unified Shared Kernel located in `app/core/shared/` containing standard, reusable platform abstractions:
1. `EngineResult[T]` (`results/engine_result.py`): Generic execution container for all business logic engines returning success status, payload data, error codes, and staged domain events.
2. `AccessDecision` & `BasePolicy[TContext, TRequest]` (`policies/`): Standardized security/domain policy evaluation pattern returning immutable `AccessDecision` value objects.
3. `SchedulerJob` (`scheduler/`): Abstract background job wrapper enforcing telemetry, timing metrics, error handling, and structured `JobResult` outputs.
4. `UnitOfWork` & `DomainEventCollector` (`uow/`, `events/`): Transaction boundary enforcing atomic commits and guaranteed post-commit domain event dispatches.

## Consequences
- Every future bounded context imports foundation abstractions from `app.core.shared` rather than creating custom implementations.
- Engine classes remain pure, database-agnostic domain rule evaluators returning `EngineResult[T]`.
- Post-commit event dispatching is enforced across all command services via `UnitOfWork`.
