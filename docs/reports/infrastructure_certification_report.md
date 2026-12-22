# Infrastructure Certification & Release Gate Report — LEVELUP AI

**Final Decision:** **CERTIFICATION PENDING** *(NOT certified — live PostgreSQL 15 and Redis 7 CI/runtime verification could not be executed from this environment because no Git remote is configured and Docker/PostgreSQL/Redis are not installed locally.)*

**Sprint 6 Module 7 Status:** **NOT STARTED**

---

## 1. Git Baseline & Commits

- **Branch:** `master`
- **Starting HEAD:** `5e20a34f4d0bf4b0dbe585338d2ba0259c041aa4`
- **Configured Git Remotes (`git remote -v`):** *None* — push to GitHub Actions is not possible from this environment.
- **Tags:** `v0.3-security`, `v0.4-game-engine`, `v0.5-hunter-system`, `v0.6-quest-schema`, `v0.7-quest-engine`, `v0.8-scheduler`, `v0.9-daily-reset-orchestrator`, `v0.9.1-daily-reset-maintenance`, `v0.9.2-streak-resets-and-penalties`, `v1.0.0-alpha`
- **Pre-existing Working-Tree Change Preserved:** `M backend/.coverage` (untouched; SHA256 `A4727AF053F8237A65BE75FBE1426223A076F9BA9AEF32A7B1EC1C173E58183F`)
- **Fixes Applied During This Gate Review:**
  - `backend/alembic/versions/0001_initial_schema_initial_baseline_schema.py`: Added PostgreSQL-only `DROP TYPE IF EXISTS ...` cleanup for all 26 named ENUM types in `downgrade()` so `downgrade base && upgrade head` succeeds idempotently on PostgreSQL 15; changed `postgresql_where="status = 'ACTIVE'"` to `sa.text("status = 'ACTIVE'")`.
  - `backend/app/models/dungeon.py`: Updated `idx_active_raid_per_hunter` to `postgresql_where=text("status = 'ACTIVE'")` for strict SQLAlchemy 2.x PostgreSQL compatibility.
  - `backend/tests/integration/test_redis_integration.py`: Added `rate_limit.reset_rate_limits()` at start of the cross-worker rate-limit test for clean isolation.

---

## 2. Gate Status Matrix

| Gate | Status | Evidence |
| :--- | :--- | :--- |
| **Git baseline verified** | **PASS** | `master` at `5e20a34`, `backend/.coverage` hash unchanged |
| **Ruff (`app tests`)** | **PASS** | `All checks passed!` (exit `0`) |
| **Pyright** | **PASS** | `0 errors, 0 warnings, 0 informations` (exit `0`) |
| **Full SQLite Pytest Suite** | **PASS** | `152 passed, 7 deselected, 18 warnings` (`89%` line coverage: `8185` stmts, `874` miss; `COVERAGE_FILE` redirected to scratch) |
| **Active Raid Partial Index Test** | **PASS** | `tests/test_dungeons.py::test_active_raid_partial_index PASSED` (after `text(...)` fix) |
| **OpenAPI 3.1.0 Generation** | **PASS** | `76` paths, `78` operations |
| **Alembic SQLite Cycle** | **PASS** | `upgrade head` (`44` tables) → `downgrade base` (`0` tables) → `upgrade head` (`44` tables) |
| **CI & Compose YAML Validation** | **PASS** | `yaml.safe_load` succeeded for `.github/workflows/ci.yml` and `backend/docker-compose.yml` |
| **Scheduler Static Config & Worker Test** | **PASS** | `backend` sets `ENABLE_SCHEDULER=false`, dedicated `scheduler` service runs `python -m app.scheduler.worker`; `test_scheduler_worker.py` passed in full suite |
| **Docker Runtime Execution** | **UNAVAILABLE** | `docker` / Docker Desktop not installed locally |
| **PostgreSQL 15 Live Integration** | **UNAVAILABLE** | `psql`/`postgres` not installed locally; port `5432` unreachable; no Git remote configured for CI run |
| **PostgreSQL 15 Alembic Cycle** | **PENDING** | Wired in `.github/workflows/ci.yml` job `postgres_integration`; awaiting push to remote |
| **PostgreSQL 15 Concurrency Tests** | **PENDING** | `test_postgres_integration.py` uses `ThreadPoolExecutor` + `threading.Barrier` + separate sessions per thread; awaiting live PG run |
| **Redis 7 Live Integration** | **UNAVAILABLE** | `redis-server`/`redis-cli` not installed locally; no Git remote configured for CI run |
| **Redis 7 Cross-Worker & TTL Tests** | **PENDING** | `test_redis_integration.py` wired in `.github/workflows/ci.yml` job `redis_integration`; awaiting push to remote |
| **GitHub Actions Remote Run** | **UNAVAILABLE** | `git remote -v` is empty — no remote repository configured |
| **Transactional Outbox Implementation** | **NOT APPLICABLE** *(Deferred)* | Documented in `docs/ADR/ADR-015-transactional-outbox.md`; deferred as a dedicated post-certification milestone |

---

## 3. Concurrency, Security & Test Review Findings

- **PostgreSQL Loot Idempotency Test (`test_pg_concurrent_duplicate_loot_claims_grant_once`):** Uses 6 concurrent threads synchronized with `threading.Barrier(6)`, each opening its own independent SQLAlchemy session/connection (`pg_session_factory()`), targeting `LootService.claim_loot` backed by `UNIQUE(user_id, idempotency_key)` on `loot_claims`. Genuinely validates DB-level race handling once run on PostgreSQL 15.
- **PostgreSQL Equipment Slot Uniqueness Test (`test_pg_concurrent_equipment_slot_uniqueness`):** Uses 4 synchronized threads on independent sessions inserting `(user_id, loadout_id, slot)` to verify `uq_equipment_user_loadout_slot`.
- **Redis Cross-Worker Tests (`test_redis_integration.py`):** Simulates two independent API workers (`worker_a`, `worker_b`) sharing one Redis 7 keyspace for both rate limiting (TTL expiry, outage fallback, recovery) and JWT `jti` revocation (TTL expiry). Fixed test isolation by calling `rate_limit.reset_rate_limits()`.
- **Migration PG 15 Readiness Fix:** Auditing the initial migration caught a real PostgreSQL blocker where `downgrade()` left behind all 26 named ENUM types (which would crash `alembic downgrade base && alembic upgrade head` on PostgreSQL). Resolved with conditional `DROP TYPE IF EXISTS` for PostgreSQL dialect.

---

## 4. Scheduler Deployment & Event Reliability Summary

- **Scheduler Deployment:** API service explicitly sets `ENABLE_SCHEDULER=false`; a single standalone `scheduler` container runs `python -m app.scheduler.worker` (with `SIGTERM`/`SIGINT` handling and `register_all_subscribers()`). Runtime container orchestration itself remains **UNAVAILABLE** locally without Docker.
- **Transactional Outbox (`ADR-015`):** Current `SQLAlchemyUnitOfWork.commit()` commits durably first, then dispatches events synchronously with `last_event_errors` recording. A crash between `db.commit()` and `event_bus.publish(...)` can still lose staged events. Implementing `outbox_events` + `FOR UPDATE SKIP LOCKED` relay inside `app.scheduler.worker` is appropriately scoped as a separate follow-up milestone once PostgreSQL 15 CI runs are green.

---

## 5. Outstanding Warnings & Known Limitations

- **Warnings in latest full pytest run (`18` total):**
  - `StarletteDeprecationWarning`: `httpx` with `starlette.testclient` deprecated (`httpx2`).
  - `PydanticDeprecatedSince20`: Class-based `config` deprecated in `app/scheduler/config.py:4`.
  - `StarletteDeprecationWarning`: `HTTP_422_UNPROCESSABLE_ENTITY` deprecated (use `HTTP_422_UNPROCESSABLE_CONTENT`).
  - Alembic `DeprecationWarning`: `No path_separator found in configuration` when overriding config programmatically in test fixture.
- **Known Limitations:**
  - Cannot run GitHub Actions, Docker Compose, PostgreSQL 15, or Redis 7 in this local environment.
  - `backend/app/core/rate_limit.py` and `backend/app/core/security.py` create a `redis.from_url(...)` client per request when Redis is enabled; pooling via a shared `ConnectionPool` is recommended as a P2 optimization.
  - `backend/.coverage` remains tracked and modified in git (excluded from commits).

---

## 6. Required Steps to Reach `INFRASTRUCTURE CERTIFIED`

1. Configure a GitHub remote (`git remote add origin <repo-url>`) and push `master`.
2. Confirm all 3 jobs in `.github/workflows/ci.yml` pass with **0 skipped tests** in Jobs 2 & 3:
   - `quality_and_unit`
   - `postgres_integration` (`postgres:15-alpine`, Alembic full cycle, 5 PG integration/concurrency tests)
   - `redis_integration` (`redis:7-alpine`, 2 Redis cross-worker/TTL/outage tests)
3. Record the green GitHub Actions run URL in this report and promote status from **CERTIFICATION PENDING** to **INFRASTRUCTURE CERTIFIED**.
