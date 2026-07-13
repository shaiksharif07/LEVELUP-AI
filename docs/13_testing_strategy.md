# Testing Strategy: LEVELUP AI

This document specifies the testing frameworks, assertions scope, mocking strategies, and continuous integration pipeline for LEVELUP AI.

---

## 1. Testing Frameworks & Setup

We implement automated testing at two tiers: backend API validations and frontend interactive unit tests.

### A. Backend Testing (Pytest)
- **Framework**: `pytest`
- **Asynchronous Testing**: `pytest-asyncio` for async FastAPI dependencies.
- **Client library**: `httpx.AsyncClient` to mock API requests without spinning up a live network port.
- **Database isolation**: For tests, we use an in-memory SQLite connection (`sqlite:///:memory:`) or a dedicated isolated test PostgreSQL database, applying Alembic schemas or metadata recreation before every run.

### B. Frontend Testing (Jest / Vitest)
- **Framework**: `Vitest` (native for Vite setups).
- **DOM Utilities**: `@testing-library/react` and `@testing-library/jest-dom`.
- **API Mocking**: Mock Axios endpoints using `msw` (Mock Service Worker) to isolate UI changes from backend stability.

---

## 2. Test Suites Coverage

```
                         ┌───────────────────┐
                         │   LEVELUP TESTS   │
                         └─────────┬─────────┘
                                   │
         ┌─────────────────────────┼─────────────────────────┐
         ▼                         ▼                         ▼
┌──────────────────┐      ┌──────────────────┐      ┌──────────────────┐
│    Unit Tests    │      │ Integration Tests│      │   E2E Testing    │
│  XP Calculation, │      │  JWT Sign-In,    │      │  User Signup ->  │
│  Stat Allocation │      │  Quest Completion│      │  Dungeon Raid    │
└──────────────────┘      └──────────────────┘      └──────────────────┘
```

### Key Areas of Assertion:
1. **Gamification Math**: Validate that XP awards update levels correctly at boundaries (e.g. going from 99 XP to 105 XP transitions to Level 2 and rolls over remaining 5 XP).
2. **Authorization Middleware**: Assert that queries without tokens return `401 Unauthorized`, and tempered tokens trigger `403 Forbidden`.
3. **Daily Reset & Penalty Checks**: Validate that failure to finish daily checklists triggers a penalty quest flag.
4. **State Distribution Integrity**: Ensure players cannot distribute more stat points than they currently own.

---

## 3. Mocking & Seed Configurations

### Database Fixture Example (`backend/tests/conftest.py`):
```python
import pytest
from sqlalchemy import create_session
from app.core.database import Base

@pytest.fixture(scope="function")
def db_session():
    # Setup in-memory SQLite base
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
```

---

## 4. CI/CD Integration
All push operations to main branches should trigger GitHub Actions workflows:
1. Check linting issues (`flake8`, `black`, `eslint`).
2. Run typescript compilations (`tsc --noEmit`).
3. Execute backend tests: `pytest`.
4. Execute frontend tests: `npm run test:run`.
