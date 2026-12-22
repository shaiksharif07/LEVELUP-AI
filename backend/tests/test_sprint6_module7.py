"""Tests for Sprint 6 Module 7: repair/trade history APIs, outbox observability, and readiness checks."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.security import create_access_token
from app.models.inventory import TradeHistory
from app.models.item import ItemCategory
from app.models.outbox import OutboxStatus
from app.models.user import InventoryItem, ItemType, Profile, User, UserRole
from app.repositories.outbox_repository import OutboxRepository


def _create_user(db: Session, role: UserRole = UserRole.PLAYER, gold: int = 500) -> tuple[User, dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"m7_{suffix}",
        email=f"m7_{suffix}@levelup.ai",
        hashed_password="hashed_password",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, level=5, power_score=100, gold=gold))
    db.commit()
    db.refresh(user)
    token = create_access_token(str(user.id), user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


def test_repair_persists_history_and_enforces_ownership(client: TestClient, db_session: Session):
    player_a, headers_a = _create_user(db_session)
    _player_b, headers_b = _create_user(db_session)

    item = InventoryItem(
        user_id=player_a.id,
        item_name="Chipped Katana",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=1,
        current_durability=40,
        max_durability=100,
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)

    repair_resp = client.post(
        f"/api/v1/inventory/items/{item.id}/repair",
        json={"cost_paid": 300},
        headers=headers_a,
    )
    assert repair_resp.status_code == 200
    assert repair_resp.json()["data"]["repaired_points"] == 60

    # Player A sees their repair record
    hist_a = client.get(
        "/api/v1/inventory/history/repairs",
        params={"item_id": str(item.id)},
        headers=headers_a,
    )
    assert hist_a.status_code == 200
    body_a = hist_a.json()
    assert body_a["success"] is True
    assert body_a["data"]["pagination"]["total"] == 1
    assert body_a["data"]["items"][0]["inventory_item_id"] == str(item.id)
    assert body_a["data"]["items"][0]["repaired_durability"] == 60
    assert body_a["data"]["items"][0]["cost_gold"] == 300

    # Player B cannot see Player A's repair record
    hist_b = client.get("/api/v1/inventory/history/repairs", headers=headers_b)
    assert hist_b.status_code == 200
    assert hist_b.json()["data"]["pagination"]["total"] == 0

    # Unauthenticated rejected
    assert client.get("/api/v1/inventory/history/repairs").status_code == 401


def test_trade_history_filters_by_role_and_isolates_users(client: TestClient, db_session: Session):
    sender, sender_headers = _create_user(db_session)
    receiver, receiver_headers = _create_user(db_session)
    _outsider, outsider_headers = _create_user(db_session)

    item = InventoryItem(
        user_id=receiver.id,
        item_name="Traded Relic",
        item_type=ItemType.ARTIFACT,
        category=ItemCategory.MATERIAL,
        quantity=1,
    )
    db_session.add(item)
    db_session.flush()
    db_session.add(
        TradeHistory(
            sender_id=sender.id,
            receiver_id=receiver.id,
            inventory_item_id=item.id,
        )
    )
    db_session.commit()

    # Sender sees it under 'all' and 'sent', not 'received'
    assert client.get("/api/v1/inventory/history/trades?role=all", headers=sender_headers).json()["data"]["pagination"]["total"] == 1
    assert client.get("/api/v1/inventory/history/trades?role=sent", headers=sender_headers).json()["data"]["pagination"]["total"] == 1
    assert client.get("/api/v1/inventory/history/trades?role=received", headers=sender_headers).json()["data"]["pagination"]["total"] == 0

    # Receiver sees it under 'received', not 'sent'
    assert client.get("/api/v1/inventory/history/trades?role=received", headers=receiver_headers).json()["data"]["pagination"]["total"] == 1
    assert client.get("/api/v1/inventory/history/trades?role=sent", headers=receiver_headers).json()["data"]["pagination"]["total"] == 0

    # Outsider sees zero trades
    assert client.get("/api/v1/inventory/history/trades", headers=outsider_headers).json()["data"]["pagination"]["total"] == 0

    # Invalid role rejected with 422
    assert client.get("/api/v1/inventory/history/trades?role=admin", headers=sender_headers).status_code == 422


def test_outbox_observability_requires_admin_and_redacts_payloads(
    client: TestClient, db_session: Session
):
    _player, player_headers = _create_user(db_session, role=UserRole.PLAYER)
    _admin, admin_headers = _create_user(db_session, role=UserRole.ADMIN)

    # RBAC: 401 unauthenticated, 403 ordinary player
    assert client.get("/api/v1/observability/outbox/summary").status_code == 401
    assert client.get("/api/v1/observability/outbox/events").status_code == 401
    assert client.get("/api/v1/observability/outbox/summary", headers=player_headers).status_code == 403
    assert client.get("/api/v1/observability/outbox/events", headers=player_headers).status_code == 403

    repo = OutboxRepository()
    now = datetime.now(timezone.utc)
    secret_user_id = uuid.uuid4()

    ev_expired = repo.enqueue(
        db_session,
        DomainEvent(
            EventType.XP_EARNED,
            secret_user_id,
            "obs_test",
            {"secret_token": "super-secret-value", "amount": 42},
        ),
        max_attempts=3,
        available_at=now - timedelta(minutes=2),
    )
    ev_expired.status = OutboxStatus.PROCESSING
    ev_expired.attempts = 1
    ev_expired.locked_by = "worker-dead"
    ev_expired.lease_expires_at = now - timedelta(seconds=30)

    ev_failed = repo.enqueue(
        db_session,
        DomainEvent(EventType.LEVEL_UP, secret_user_id, "obs_test", {"new_level": 9}),
        max_attempts=1,
    )
    ev_failed.status = OutboxStatus.FAILED
    ev_failed.attempts = 1
    ev_failed.last_error = "handler exploded"

    ev_published = repo.enqueue(
        db_session,
        DomainEvent(EventType.GOLD_GRANTED, secret_user_id, "obs_test", {"amount": 10}),
    )
    ev_published.status = OutboxStatus.PUBLISHED
    ev_published.published_at = now

    db_session.commit()

    # Summary counts
    summary_resp = client.get("/api/v1/observability/outbox/summary", headers=admin_headers)
    assert summary_resp.status_code == 200
    summary = summary_resp.json()["data"]
    assert summary["processing"] == 1
    assert summary["failed"] == 1
    assert summary["published"] == 1
    assert summary["expired_leases"] == 1
    assert summary["total"] == 3

    # Expired-only filter and strict payload/PII redaction
    events_resp = client.get(
        "/api/v1/observability/outbox/events?expired_only=true",
        headers=admin_headers,
    )
    assert events_resp.status_code == 200
    raw_text = events_resp.text
    assert "super-secret-value" not in raw_text
    assert str(secret_user_id) not in raw_text
    items = events_resp.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["status"] == "PROCESSING"
    assert items[0]["payload_keys"] == ["amount", "secret_token"]
    assert items[0]["locked_by"] == "worker-dead"


def test_liveness_and_readiness_probes_distinguish_critical_state(
    client: TestClient, monkeypatch
):
    # Liveness probe stays 200 even when Redis is down
    with patch("app.main.ping_redis", return_value=(False, None)):
        live_resp = client.get("/health/live")
        assert live_resp.status_code == 200
        assert live_resp.json()["status"] == "alive"

        ready_down = client.get("/health/ready")
        assert ready_down.status_code == 503
        assert ready_down.json()["status"] == "unready"
        assert ready_down.json()["components"]["redis"] == "unhealthy"

    # Ready when DB + Redis are healthy and scheduler is disabled
    monkeypatch.setattr(settings, "ENABLE_SCHEDULER", False)
    monkeypatch.setattr(settings, "OUTBOX_ENABLED", False)
    with patch("app.main.ping_redis", return_value=(True, 1.25)):
        ready_ok = client.get("/health/ready")
        assert ready_ok.status_code == 200
        body = ready_ok.json()
        assert body["status"] == "ready"
        assert body["components"]["database"] == "healthy"
        assert body["components"]["redis"] == "healthy"
        assert body["components"]["scheduler"] == "disabled"
        assert body["components"]["outbox"] == "disabled"

    # Unready when scheduler is enabled but not running
    monkeypatch.setattr(settings, "ENABLE_SCHEDULER", True)
    mock_sched = MagicMock()
    mock_sched.is_running.return_value = False
    with (
        patch("app.main.ping_redis", return_value=(True, 0.8)),
        patch.object(client.app.state, "scheduler", mock_sched, create=True),  # type: ignore[attr-defined]
    ):
        ready_sched_down = client.get("/health/ready")
        assert ready_sched_down.status_code == 503
        assert ready_sched_down.json()["components"]["scheduler"] == "unhealthy"

    # Outbox enabled reports counts cleanly without exposing payloads
    monkeypatch.setattr(settings, "ENABLE_SCHEDULER", False)
    monkeypatch.setattr(settings, "OUTBOX_ENABLED", True)
    with patch("app.main.ping_redis", return_value=(True, 0.9)):
        ready_outbox = client.get("/health/ready")
        assert ready_outbox.status_code == 200
        assert ready_outbox.json()["components"]["outbox"] == "healthy"
        assert "pending" in ready_outbox.json()["details"]["outbox"]
