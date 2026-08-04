# Technical Debt Register — LEVELUP AI v1.0.0-alpha

This document tracks identified technical debt items, refactoring opportunities, and future architectural enhancements for **LEVELUP AI**.

---

## 1. Technical Debt Inventory

| Item ID | Category | Description | Severity | Impact | Target Release |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **DEBT-001** | Async I/O | Migration of synchronous database sessions to SQLAlchemy `AsyncSession` for high-concurrency scaling. | Medium | Increases async throughput under >5,000 req/sec load. | `v1.1.0` |
| **DEBT-002** | Event Broker | Migration of in-memory synchronous `EventBus` to Redis Pub/Sub / RabbitMQ for distributed event handling. | Low | Enables horizontal scaling across multiple worker instances. | `v1.2.0` |
| **DEBT-003** | Frontend Integration | Mobile/Web frontend client SDK auto-generation from OpenAPI spec. | Low | Improves client developer productivity. | `v1.1.0` |

---

## 2. Low Risk Debt Evaluation

All currently open debt items are low-to-medium risk and do not block the **v1.0.0-alpha** release certification.
