# Changelog — LEVELUP AI

All notable changes to LEVELUP AI are documented in this file in adherence to [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) standards and Semantic Versioning.

---

## [v1.0.0-alpha] - 2026-08-04

### Added
- **Clean Architecture Core Foundation**: Pure domain calculation engines (`CombatCalculator`, `RewardEngine`, `LevelEngine`, `RankEngine`, `TitleEngine`, `StatCalculationEngine`, `StreakEngine`).
- **Domain Event Bus & Subscribers**: Transactional Event Bus supporting async subscribers (`NotificationSubscriber`, `TimelineSubscriber`, `AuditSubscriber`, `RankSubscriber`).
- **Authentication & Security System**: Argon2id password hashing, JWT Bearer access/refresh token rotation, role-based access control (`PLAYER`, `ADMIN`), and rate limiting middleware.
- **Quest Lifecycle & Dynamic Generation Engine**: Daily, weekly, and monthly quest templates, selection policies, verification loop, and idempotent reward claiming.
- **Dungeon Combat & Raid Subsystem**: Gate key validation, dungeon instance generation, combat damage formula execution, and victory reward processing.
- **Equipment & Inventory Subsystem**: Item template catalog, loadouts, active slot equipping/unequipping, and dynamic power score recalculation.
- **Hunter Progression & Title System**: 8 baseline attributes, stat point spending, active title equip modifiers, and rank shifts (Rank E through Rank S).
- **Background Scheduler & Resets**: Cron-based scheduler engine executing daily, weekly, and monthly reset jobs.
- **Comprehensive Quality Suite**: 8 End-to-End Integration Scenario tests, Performance Benchmark suite (`tests/benchmark_suite.py`), 91 Pytest integration & unit tests with 88% overall test coverage.

### Fixed
- Fixed SQLAlchemy filter expressions using explicit `.is_(True)` and `.is_(False)` calls.
- Resolved type annotations across `DailyProgress` model and Pydantic response models.
- Resolved datetime timezone awareness handling across quest expiration calculations.

### Certified Quality Gates
- **Ruff**: 0 linting or style violations across `app/` and `tests/`.
- **Pyright**: 0 static type errors, 0 warnings.
- **Pytest**: 91 / 91 tests passing (100%).
- **Coverage**: 88% total coverage (Domain Engines > 90-100%).
