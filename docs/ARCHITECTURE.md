# Architecture Documentation — LEVELUP AI v1.0.0-alpha

## 1. System Overview & Architectural Vision

LEVELUP AI is engineered following **Clean Architecture**, **Domain-Driven Design (DDD)**, and **Command Query Responsibility Segregation (CQRS)**.

The system decouples core business logic (stat calculation, combat damage, level formulas) from I/O frameworks, ORM models, and HTTP presentation layers.

```mermaid
graph TD
    Client["Client / Frontend"] --> API["FastAPI Endpoint Layer (app/api/)"]
    API --> Services["Application Services / CQRS Handlers (app/services/)"]
    Services --> UnitOfWork["Unit of Work & Repositories (app/repositories/)"]
    Services --> Engines["Pure Domain Engines (app/engines/)"]
    Services --> EventBus["Transactional Event Bus (app/core/events/)"]
    EventBus --> Subscribers["Domain Event Subscribers (app/core/events/subscribers/)"]
    UnitOfWork --> DB[("PostgreSQL / SQLite Database")]
```

---

## 2. Bounded Contexts & Domain Components

1. **Authentication & Authorization (`app.services.auth_service`)**:
   - Manages user identity, Argon2id password hashing, JWT creation/validation, and RBAC authorization.

2. **Hunter Progression Context (`app.engines.progression_engine`, `app.engines.stat_calculation_engine`)**:
   - Manages user profiles, attribute allocation, power score calculations, and rank shift determinations.

3. **Quest System Context (`app.engines.quest_generation_engine`, `app.engines.quest_lifecycle_engine`)**:
   - Manages quest template catalogs, difficulty providers, dynamic quest generation, verification pipelines, and idempotent reward claims.

4. **Combat & Dungeon Context (`app.engines.combat_engine`, `app.services.dungeon_service`)**:
   - Manages gate keys, dungeon instances, combat rounds, physical/magical damage formulas, and raid completion logic.

5. **Equipment & Inventory Context (`app.services.equipment_service`, `app.engines.equipment_engine`)**:
   - Manages inventory items, active gear loadouts, equipment swapping, and stat modifier applications.

---

## 3. Key Design Patterns

- **Pure Engine Pattern**: Pure calculation functions with zero side-effects.
- **Repository & Unit of Work**: Abstract data access interfaces with transactional `commit`/`rollback` control.
- **Synchronous Transactional Event Bus**: Decoupled domain event notifications without distributed transaction complexity.
- **CQRS**: Separate read and write paths for optimized query performance.
