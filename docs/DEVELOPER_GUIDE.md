# Developer Guide — LEVELUP AI v1.0.0-alpha

Welcome to the **LEVELUP AI** codebase! This guide provides instructions for environment setup, project structure, testing workflows, and enterprise coding guidelines.

---

## 1. Project Directory Layout

```text
sololeveling/
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI routers, endpoints, dependencies
│   │   ├── core/         # Config, security, exceptions, events, database setup
│   │   ├── engines/      # Pure domain calculation engines
│   │   ├── models/       # SQLAlchemy database models
│   │   ├── policies/     # Domain business policies & constraints
│   │   ├── repositories/ # Abstract & SQLAlchemy repositories
│   │   ├── scheduler/    # Background job scheduler engine
│   │   ├── schemas/      # Pydantic request/response DTO schemas
│   │   └── services/     # Application services & CQRS use cases
│   ├── docs/reports/     # Audit reports & benchmark data
│   ├── tests/            # Integration, scenario, and benchmark tests
│   └── pyproject.toml    # Tool configs (Ruff, Pytest, Coverage)
├── docs/                 # System architecture and API guides
├── CHANGELOG.md          # Release history
└── RELEASE_NOTES.md      # Alpha release announcement
```

---

## 2. Development & Quality Workflows

### 2.1 Code Style & Linting (Ruff)
```bash
# Check code style
python -m ruff check app tests

# Automatically fix linting issues
python -m ruff check --fix app tests
```

### 2.2 Static Type Checking (Pyright)
```bash
pyright
```

### 2.3 Unit & Integration Testing (Pytest & Coverage)
```bash
# Run pytest suite
python -m pytest

# Run with coverage report
python -m pytest --cov=app --cov-report=term-missing
```

### 2.4 Performance Benchmarking
```bash
python tests/benchmark_suite.py
```

---

## 3. Contribution & Coding Rules

- **Incremental Implementation**: Build and test feature modules in isolation.
- **Pure Engine Isolation**: Keep domain engines pure (no DB I/O inside `app/engines/`).
- **Zero Suppression Policy**: Never swallow exceptions or comment out failing assertions.
