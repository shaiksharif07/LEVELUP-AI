# ADR-001: clean-architecture

## Status
Approved

## Context
As the codebase grows to support future gamified modules (Workouts, Study, Finance, Habits, Reading), keeping domain business logic separate from API routing and database persistence is critical to avoid duplication, maintain high testability, and support modular extensions.

## Decision
We separate application logic into three main layers under `backend/app/`:
1. **Models/Schemas**: Represents base data structures.
2. **Engines**: Dedicated single-responsibility mathematical modules implementing pure business logic (e.g., XP calculations, Power Score formulas).
3. **Services/Event Subscribers**: Coordinators that consume events and map user interactions back to core engines.

## Consequences
- Highly testable codebase: Math engines can be unit-tested without complex database mocks.
- Future quest integration is clean: The Quest system can call engines directly without crossing dependency boundaries.
