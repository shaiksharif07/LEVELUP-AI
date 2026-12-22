"""Performance Benchmark Suite for LEVELUP AI v1.0.0-alpha.

Measures p50, p95, p99 latencies, throughput (ops/sec), query counts, and memory consumption
across key engines, services, repositories, event bus, and API endpoints.
"""

import math
import os
import sys
import time
import tracemalloc
from typing import Any, Dict, List

sys.path.insert(0, os.path.abspath("."))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.deps import get_db  # noqa: E402
from app.core.database import Base  # noqa: E402
from app.core.events.base_event import DomainEvent  # noqa: E402
from app.core.events.event_bus import event_bus  # noqa: E402
from app.core.events.event_types import EventType  # noqa: E402
from app.core.unit_of_work import SQLAlchemyUnitOfWork  # noqa: E402
from app.engines.combat_engine import CombatCalculator, CombatParticipant  # noqa: E402
from app.engines.quest_generation_engine import QuestGenerationEngine  # noqa: E402
from app.engines.reward_engine import award_gold  # noqa: E402
from app.main import app  # noqa: E402
from app.models.quest import (  # noqa: E402
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestTemplate,
)
from app.models.user import HunterAttribute, Profile, User  # noqa: E402
from app.repositories.equipment_repository import (
    SQLAlchemyEquipmentRepository,  # noqa: E402
)


def percentile(data: List[float], pct: float) -> float:
    if not data:
        return 0.0
    sorted_data = sorted(data)
    k = (len(sorted_data) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_data[int(k)]
    d0 = sorted_data[int(f)] * (c - k)
    d1 = sorted_data[int(c)] * (k - f)
    return d0 + d1


def run_benchmarks() -> Dict[str, Any]:
    # Setup In-Memory DB Engine
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    query_counter = {"count": 0}

    @event.listens_for(engine, "before_cursor_execute")
    def count_sql_queries(conn, cursor, statement, parameters, context, executemany):
        query_counter["count"] += 1

    db = TestingSessionLocal()

    # Seed Baseline User and Data
    user = User(username="bench_user", email="bench@levelup.ai", hashed_password="hashed")
    db.add(user)
    db.commit()
    db.refresh(user)

    profile = Profile(user_id=user.id, level=10, power_score=1500, gold=1000, xp=500)
    db.add(profile)
    for name in ["strength", "agility", "vitality", "intelligence", "perception", "discipline", "knowledge", "charisma"]:
        db.add(HunterAttribute(profile_id=user.id, name=name, current_value=20))
    db.commit()

    results = {}
    tracemalloc.start()

    # -------------------------------------------------------------
    # 1. EVENT BUS BENCHMARK
    # -------------------------------------------------------------
    latencies = []
    query_counter["count"] = 0
    start_time = time.perf_counter()
    iterations = 500
    for _ in range(iterations):
        t0 = time.perf_counter()
        event_bus.publish(db, DomainEvent(event_type=EventType.WORKOUT_COMPLETED, user_id=user.id, source="benchmark"))
        latencies.append((time.perf_counter() - t0) * 1000)
    total_time = time.perf_counter() - start_time

    results["Event Bus"] = {
        "iterations": iterations,
        "total_time_ms": round(total_time * 1000, 2),
        "throughput_ops_sec": round(iterations / total_time, 2),
        "p50_ms": round(float(percentile(latencies, 50)), 4),
        "p95_ms": round(float(percentile(latencies, 95)), 4),
        "p99_ms": round(float(percentile(latencies, 99)), 4),
        "query_count": query_counter["count"],
    }

    # -------------------------------------------------------------
    # 2. QUEST GENERATION & LIFECYCLE ENGINE BENCHMARK
    # -------------------------------------------------------------
    template = QuestTemplate(
        title="Bench Quest",
        description="Benchmarking Quest Engine",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.NORMAL,
        difficulty_score=30,
        version=1,
        is_active=True,
    )
    db.add(template)
    db.commit()

    uow = SQLAlchemyUnitOfWork(db)
    gen_engine = QuestGenerationEngine()

    latencies = []
    query_counter["count"] = 0
    start_time = time.perf_counter()
    iterations = 200
    for _ in range(iterations):
        t0 = time.perf_counter()
        gen_engine.generate_quests_for_hunter(db, user.id, QuestFrequency.DAILY)
        latencies.append((time.perf_counter() - t0) * 1000)
    total_time = time.perf_counter() - start_time

    results["Quest Engine"] = {
        "iterations": iterations,
        "total_time_ms": round(total_time * 1000, 2),
        "throughput_ops_sec": round(iterations / total_time, 2),
        "p50_ms": round(float(percentile(latencies, 50)), 4),
        "p95_ms": round(float(percentile(latencies, 95)), 4),
        "p99_ms": round(float(percentile(latencies, 99)), 4),
        "query_count": query_counter["count"],
    }

    # -------------------------------------------------------------
    # 3. COMBAT DAMAGE & DUNGEON ENGINE BENCHMARK
    # -------------------------------------------------------------
    attacker = CombatParticipant(
        name="Hunter", attack_power=1500, magic_power=500, defense=200,
        magic_defense=200, accuracy=0.9, evasion=0.1, critical_chance=0.25, critical_damage=1.5
    )
    defender = CombatParticipant(
        name="Boss", attack_power=800, magic_power=300, defense=400,
        magic_defense=300, accuracy=0.8, evasion=0.05, critical_chance=0.1, critical_damage=1.2
    )

    latencies = []
    query_counter["count"] = 0
    start_time = time.perf_counter()
    iterations = 1000
    for _ in range(iterations):
        t0 = time.perf_counter()
        CombatCalculator.calculate_physical_damage(attacker, defender, is_critical=True)
        latencies.append((time.perf_counter() - t0) * 1000)
    total_time = time.perf_counter() - start_time

    results["Combat & Dungeon Engine"] = {
        "iterations": iterations,
        "total_time_ms": round(total_time * 1000, 2),
        "throughput_ops_sec": round(iterations / total_time, 2),
        "p50_ms": round(float(percentile(latencies, 50)), 4),
        "p95_ms": round(float(percentile(latencies, 95)), 4),
        "p99_ms": round(float(percentile(latencies, 99)), 4),
        "query_count": query_counter["count"],
    }

    # -------------------------------------------------------------
    # 4. REWARD ENGINE BENCHMARK
    # -------------------------------------------------------------
    latencies = []
    query_counter["count"] = 0
    start_time = time.perf_counter()
    iterations = 500
    for _ in range(iterations):
        t0 = time.perf_counter()
        award_gold(db, user.id, 50)
        latencies.append((time.perf_counter() - t0) * 1000)
    total_time = time.perf_counter() - start_time

    results["Reward Engine"] = {
        "iterations": iterations,
        "total_time_ms": round(total_time * 1000, 2),
        "throughput_ops_sec": round(iterations / total_time, 2),
        "p50_ms": round(float(percentile(latencies, 50)), 4),
        "p95_ms": round(float(percentile(latencies, 95)), 4),
        "p99_ms": round(float(percentile(latencies, 99)), 4),
        "query_count": query_counter["count"],
    }

    # -------------------------------------------------------------
    # 5. REPOSITORY LAYER BENCHMARK
    # -------------------------------------------------------------
    eq_repo = SQLAlchemyEquipmentRepository()
    latencies = []
    query_counter["count"] = 0
    start_time = time.perf_counter()
    iterations = 300
    for _ in range(iterations):
        t0 = time.perf_counter()
        eq_repo.list_equipped_items(uow, user.id)
        latencies.append((time.perf_counter() - t0) * 1000)
    total_time = time.perf_counter() - start_time

    results["Repository Layer"] = {
        "iterations": iterations,
        "total_time_ms": round(total_time * 1000, 2),
        "throughput_ops_sec": round(iterations / total_time, 2),
        "p50_ms": round(float(percentile(latencies, 50)), 4),
        "p95_ms": round(float(percentile(latencies, 95)), 4),
        "p99_ms": round(float(percentile(latencies, 99)), 4),
        "query_count": query_counter["count"],
    }

    # -------------------------------------------------------------
    # 6. FASTAPI ENDPOINTS BENCHMARK (TestClient)
    # -------------------------------------------------------------
    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        # Generate token for bench_user
        from app.core.security import create_access_token
        token = create_access_token(subject=str(user.id), role="player")
        headers = {"Authorization": f"Bearer {token}"}

        latencies = []
        query_counter["count"] = 0
        start_time = time.perf_counter()
        iterations = 100
        for _ in range(iterations):
            t0 = time.perf_counter()
            client.get("/api/v1/users/me", headers=headers)
            latencies.append((time.perf_counter() - t0) * 1000)
        total_time = time.perf_counter() - start_time

        results["API Endpoint GET /users/me"] = {
            "iterations": iterations,
            "total_time_ms": round(total_time * 1000, 2),
            "throughput_ops_sec": round(iterations / total_time, 2),
            "p50_ms": round(float(percentile(latencies, 50)), 4),
            "p95_ms": round(float(percentile(latencies, 95)), 4),
            "p99_ms": round(float(percentile(latencies, 99)), 4),
            "query_count": query_counter["count"],
        }
    app.dependency_overrides.clear()

    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    results["System Resource Footprint"] = {
        "current_memory_mb": round(current_mem / (1024 * 1024), 2),
        "peak_memory_mb": round(peak_mem / (1024 * 1024), 2),
    }

    db.close()
    return results


def test_benchmark_performance_suite():
    res = run_benchmarks()
    assert res is not None
    assert "Event Bus" in res
    assert "Quest Engine" in res
    assert "Combat & Dungeon Engine" in res
    assert "Reward Engine" in res
    assert "Repository Layer" in res
    assert "API Endpoint GET /users/me" in res
    assert res["API Endpoint GET /users/me"]["p95_ms"] < 200.0


if __name__ == "__main__":
    import json
    bench_data = run_benchmarks()
    print(json.dumps(bench_data, indent=2))
