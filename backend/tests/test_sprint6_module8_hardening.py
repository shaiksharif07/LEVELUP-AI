"""Sprint 6 Module 8 hardening tests: deprecation cleanup, atomicity, and thread-safety."""

import threading
import uuid
import warnings
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import redis_client
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import ValidationException
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.inventory import RepairHistory
from app.models.item import ItemCategory
from app.models.outbox import OutboxStatus
from app.models.user import InventoryItem, ItemType, Profile, User, UserRole
from app.repositories.outbox_repository import OutboxRepository
from app.scheduler.config import SchedulerSettings
from app.services.inventory_command_service import InventoryCommandService


def _create_user(db: Session, role: UserRole = UserRole.PLAYER) -> tuple[User, dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"m8_{suffix}",
        email=f"m8_{suffix}@levelup.ai",
        hashed_password="hashed_password",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=5, power_score=100, gold=500))
    db.commit()
    db.refresh(user)
    token = create_access_token(str(user.id), user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


def test_validation_exception_and_scheduler_settings_emit_zero_deprecation_warnings(monkeypatch):
    monkeypatch.setenv("SCHEDULER_OUTBOX_LEASE_SECONDS", "90")
    monkeypatch.setenv("SCHEDULER_OUTBOX_POLL_SECONDS", "7")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)
        exc = ValidationException("bad payload")
        cfg = SchedulerSettings()

    assert exc.status_code == 422
    assert cfg.outbox_lease_seconds == 90
    assert cfg.outbox_poll_seconds == 7
    relevant = [
        w for w in caught if "HTTP_422_UNPROCESSABLE_ENTITY" in str(w.message) or "class-based `config`" in str(w.message)
    ]
    assert relevant == []


def test_repair_history_failure_rolls_back_durability_update(db_session: Session):
    user, _ = _create_user(db_session)
    item = InventoryItem(
        user_id=user.id,
        item_name="Atomic Dagger",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=1,
        current_durability=50,
        max_durability=100,
    )
    db_session.add(item)
    db_session.commit()
    item_id = item.id

    svc = InventoryCommandService()
    uow = SQLAlchemyUnitOfWork(db_session)
    with patch(
        "app.repositories.history_repository.HistoryRepository.record_repair",
        side_effect=RuntimeError("audit write failed"),
    ):
        with pytest.raises(RuntimeError, match="audit write failed"):
            svc.repair_item(uow=uow, user_id=user.id, item_id=item_id, cost_paid=250)

    db_session.expire_all()
    reloaded = db_session.get(InventoryItem, item_id)
    assert reloaded is not None
    assert reloaded.current_durability == 50
    records = (
        db_session.execute(
            select(RepairHistory).where(RepairHistory.inventory_item_id == item_id)
        )
        .scalars()
        .all()
    )
    assert records == []


def test_outbox_observability_filters_and_pagination_limits(
    client: TestClient, db_session: Session
):
    _admin, admin_headers = _create_user(db_session, role=UserRole.ADMIN)
    repo = OutboxRepository()
    uid = uuid.uuid4()

    ev_a = repo.enqueue(
        db_session,
        DomainEvent(EventType.XP_EARNED, uid, "m8_filter", {"k": 1}),
    )
    ev_a.status = OutboxStatus.FAILED
    repo.enqueue(
        db_session,
        DomainEvent(EventType.GOLD_GRANTED, uid, "m8_filter", {"k": 2}),
    )
    db_session.commit()

    # Status + event_type filter
    resp = client.get(
        "/api/v1/observability/outbox/events",
        params={"status": "FAILED", "event_type": "xp_earned"},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["pagination"]["total"] == 1
    assert data["items"][0]["event_type"] == "xp_earned"
    assert data["items"][0]["status"] == "FAILED"

    # Safe pagination limit (> 100 rejected)
    too_big = client.get(
        "/api/v1/observability/outbox/events",
        params={"page_size": 101},
        headers=admin_headers,
    )
    assert too_big.status_code == 422


def test_redis_pool_is_thread_safe_and_returns_single_instance():
    redis_client.close_redis_pool()
    barrier = threading.Barrier(8)

    def _fetch(_idx: int):
        barrier.wait()
        return redis_client.get_redis_client()

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            clients = list(pool.map(_fetch, range(8)))
        pool_ids = {id(c.connection_pool) for c in clients}
        client_ids = {id(c) for c in clients}
        assert len(pool_ids) == 1
        assert len(client_ids) == 1
    finally:
        redis_client.close_redis_pool()
