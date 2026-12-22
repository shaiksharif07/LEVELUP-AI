"""Security regression tests for Phase A stabilization fixes (DEF-01, DEF-02, DEF-03, DEF-06, DEF-10)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import create_access_token, get_password_hash
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.inventory import InventoryContainer
from app.models.item import ContainerType, ContainerVisibility, ItemCategory
from app.models.user import InventoryItem, ItemType, Profile, User, UserRole
from app.services.inventory_command_service import InventoryCommandService
from app.services.progression_service import ProgressionService


def _make_user_headers(db_session: Session, role: UserRole) -> tuple[User, dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"sec_{role.value}_{suffix}",
        email=f"sec_{role.value}_{suffix}@levelup.ai",
        hashed_password=get_password_hash("StrongPass123!"),
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(Profile(user_id=user.id, level=5, xp=0, gold=100, power_score=500))
    db_session.commit()
    db_session.refresh(user)
    token = create_access_token(subject=str(user.id), role=user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


def test_def01_forgot_password_never_exposes_token(client: TestClient, db_session: Session):
    user, _ = _make_user_headers(db_session, UserRole.PLAYER)
    known = client.post("/api/v1/auth/forgot-password", json={"email": user.email})
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "missing@levelup.ai"})

    assert known.status_code == 200
    assert unknown.status_code == 200
    assert known.json() == unknown.json()
    assert "reset_token_stub" not in known.json()
    assert "token" not in known.json()


def test_def02_progression_process_requires_admin_and_non_negative(client: TestClient, db_session: Session):
    _, player_headers = _make_user_headers(db_session, UserRole.PLAYER)
    _, admin_headers = _make_user_headers(db_session, UserRole.ADMIN)

    # Player blocked (403)
    player_resp = client.post(
        "/api/v1/progression/process",
        json={"xp_gained": 999999, "gold_gained": 999999, "source": "cheat"},
        headers=player_headers,
    )
    assert player_resp.status_code == 403

    # Admin cannot pass negative values (422)
    neg_resp = client.post(
        "/api/v1/progression/process",
        json={"xp_gained": -10, "gold_gained": -50},
        headers=admin_headers,
    )
    assert neg_resp.status_code == 422

    # Service-level negative guard
    svc = ProgressionService()
    with pytest.raises(ValueError, match="negative"):
        svc.process_progression_reward(SQLAlchemyUnitOfWork(db_session), uuid.uuid4(), xp_gained=-1)


def test_def03_inventory_mint_requires_admin(client: TestClient, db_session: Session):
    _, player_headers = _make_user_headers(db_session, UserRole.PLAYER)
    _, admin_headers = _make_user_headers(db_session, UserRole.ADMIN)

    payload = {
        "item_name": "Mythic Hack Blade",
        "item_type": "weapon",
        "category": "weapon",
        "quantity": 1,
        "power_bonus": 9999,
        "rarity": "Mythic",
    }
    assert client.post("/api/v1/inventory/items", json=payload, headers=player_headers).status_code == 403
    assert client.post("/api/v1/inventory/items", json=payload, headers=admin_headers).status_code == 201


def test_def10_jwt_secret_validation_outside_dev():
    # Dev and test allow default secret
    Settings(ENV="development").validate_security_settings()
    Settings(ENV="test").validate_security_settings()

    # Production rejects default, known-dev, and short secrets without leaking secret text
    known_dev = "SuperSecretJwtSigningKeyForDevelopmentPurposesOnly9876"
    with pytest.raises(RuntimeError) as exc1:
        Settings(ENV="production", JWT_SECRET_KEY="default_secret_key_change_in_production").validate_security_settings()
    assert "default_secret_key_change_in_production" not in str(exc1.value)

    with pytest.raises(RuntimeError) as exc2:
        Settings(ENV="production", JWT_SECRET_KEY=known_dev).validate_security_settings()
    assert known_dev not in str(exc2.value)

    with pytest.raises(RuntimeError):
        Settings(ENV="staging", JWT_SECRET_KEY="short_secret").validate_security_settings()

    # Strong secret passes
    Settings(ENV="production", JWT_SECRET_KEY="x" * 48).validate_security_settings()


def test_def06_container_deletion_preserves_player_items(db_session: Session):
    # Enable SQLite FK enforcement to verify real ON DELETE SET NULL behavior
    @event.listens_for(db_session.bind, "connect")
    def _set_fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    user, _ = _make_user_headers(db_session, UserRole.PLAYER)
    container = InventoryContainer(
        owner_id=user.id,
        name="Temp Vault",
        container_type=ContainerType.VAULT,
        visibility=ContainerVisibility.PRIVATE,
    )
    db_session.add(container)
    db_session.flush()

    item = InventoryItem(
        user_id=user.id,
        container_id=container.id,
        item_name="Relic Sword",
        item_type=ItemType.WEAPON,
        category=ItemCategory.WEAPON,
        quantity=1,
    )
    db_session.add(item)
    db_session.commit()

    # Service soft-delete reassigns items to main inventory (container_id=None)
    cmd = InventoryCommandService()
    reassigned = cmd.delete_container(SQLAlchemyUnitOfWork(db_session), user.id, container.id)
    assert reassigned == 1

    db_session.refresh(item)
    assert item.deleted_at is None
    assert item.container_id is None
    assert item.user_id == user.id
