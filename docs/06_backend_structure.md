# Backend Structure: LEVELUP AI

This document describes the design patterns, layouts, and responsibilities of each module in the FastAPI backend codebase.

---

## 1. Directory Blueprint

```
backend/
├── app/
│   ├── api/
│   │   ├── deps.py          # Route dependencies (JWT checks, DB sessions)
│   │   ├── endpoints/
│   │   │   ├── auth.py      # Registration & tokens
│   │   │   ├── dungeons.py  # Gate raids endpoints
│   │   │   ├── quests.py    # Daily & Custom quests
│   │   │   └── users.py     # Profile & Stat points assignment
│   │   └── router.py        # Combines routers with /api/v1 prefix
│   ├── core/
│   │   ├── config.py        # Settings validation (Pydantic BaseSettings)
│   │   ├── database.py      # Sessionmaker and declarative base
│   │   ├── logging.py       # Custom log formatters
│   │   └── security.py      # Password hashing, JWT encoding/decoding
│   ├── models/
│   │   ├── dungeon.py       # Dungeon and Raid SQL models
│   │   ├── quest.py         # Quest database model
│   │   ├── stats.py         # Attributes model (Strength, Agility, etc.)
│   │   └── user.py          # User authentication and status details
│   ├── schemas/
│   │   ├── dungeon.py       # Dungeon Pydantic request/responses
│   │   ├── quest.py         # Quest Pydantic validations
│   │   ├── stats.py         # Stat update validations
│   │   └── user.py          # Registration, login and profile schemas
│   ├── services/
│   │   ├── gamification.py  # Calculations for XP, Level Up, and Ranks
│   │   └── quest_service.py # Creation, reset, and penalty check handlers
│   └── main.py              # Application entry, CORS, and startup hooks
├── requirements.txt         # Package dependencies
└── tests/                   # Test suite using pytest
```

---

## 2. Key Modules & Setup Details

### A. Core Configurations (`app/core/config.py`)
- Leverages Pydantic `BaseSettings` to load environment variables.
- Validates Postgres URLs, JWT secrets, and CORS origins.
- Declares application details like environment stage (`development` / `production`).

### B. Dependency Injection (`app/api/deps.py`)
- Exposes `get_db` to yield an active database session scoped to the request cycle, ensuring connections return to the pool correctly.
- Exposes `get_current_user` which parses authorization headers, extracts JWT claims, and retrieves the active user model.

### C. Gamification Engine (`app/services/gamification.py`)
- Centralized logic to calculate Level updates based on target thresholds.
- Formula for Level threshold: `XP_needed = 100 * (current_level ^ 1.5)`
- Logic to upgrade user Hunter rank:
  - Level 1-10: **E-Rank**
  - Level 11-25: **D-Rank**
  - Level 26-45: **C-Rank**
  - Level 46-70: **B-Rank**
  - Level 71-99: **A-Rank**
  - Level 100+: **S-Rank**

### D. Middleware and CORS (`app/main.py`)
- Sets up standard HTTP exception handlers to return normalized JSON error outputs.
- Adds CORS middleware allowing frontend requests during development.
