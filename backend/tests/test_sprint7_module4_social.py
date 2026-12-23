"""Comprehensive tests for Sprint 7 Module 4: Social System & Guilds."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from alembic import command
from app.api.deps import get_db
from app.core.config import settings
from app.core.database import Base
from app.core.events.event_types import EventType
from app.core.exceptions import ConflictException, ForbiddenException
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.main import app
from app.models.outbox import OutboxEvent
from app.models.social import (
    FriendRequest,
    FriendRequestStatus,
    Friendship,
    Guild,
    GuildMembership,
    GuildRole,
    ProfileVisibility,
)
from app.models.user import Profile, User, UserRole
from app.services.account_deletion_service import AccountDeletionService
from app.services.guild_service import GuildService
from app.services.social_service import SocialService


def _make_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_fk(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    return engine


@pytest.fixture()
def social_env():
    engine = _make_engine()
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    reset_rate_limits()

    def _override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    try:
        yield client, factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _create_hunter(
    db,
    username: str,
    *,
    is_active: bool = True,
    role: UserRole = UserRole.PLAYER,
    visibility: ProfileVisibility = ProfileVisibility.PUBLIC,
    level: int = 5,
):
    u = User(
        username=username,
        email=f"{username}@levelup.ai",
        hashed_password="super_secret_hashed_value",
        is_active=is_active,
        role=role,
    )
    db.add(u)
    db.flush()
    db.add(
        Profile(
            user_id=u.id,
            level=level,
            power_score=level * 100,
            profile_visibility=visibility.value,
        )
    )
    db.commit()
    db.refresh(u)
    return u


def _auth(user: User) -> dict[str, str]:
    token = create_access_token(str(user.id), user.role.value)
    return {"Authorization": f"Bearer {token}"}


def test_player_discovery_privacy_and_sensitive_field_exclusion(social_env):
    client, factory = social_env
    with factory() as db:
        alice = _create_hunter(db, "alice_disc")
        bob = _create_hunter(db, "bob_priv", visibility=ProfileVisibility.PRIVATE)
        carol = _create_hunter(db, "carol_fr", visibility=ProfileVisibility.FRIENDS_ONLY)
        inactive = _create_hunter(db, "ghost_user", is_active=False)
        alice_id, bob_id, carol_id, inactive_id = alice.id, bob.id, carol.id, inactive.id

    # Sensitive fields NEVER exposed on public or authenticated discovery DTOs
    res_pub = client.get(f"/api/v1/players/{alice_id}/public")
    assert res_pub.status_code == 200
    data = res_pub.json()["data"]
    assert data["username"] == "alice_disc"
    assert data["is_restricted"] is False
    for forbidden_key in ("email", "hashed_password", "failed_login_attempts", "locked_until"):
        assert forbidden_key not in data

    # Inactive/deleted user excluded from search & returns 404
    assert client.get(f"/api/v1/players/{inactive_id}/public").status_code == 404

    # Private profile returns restricted minimal DTO to stranger
    res_priv = client.get(f"/api/v1/players/{bob_id}", headers=_auth(alice))
    assert res_priv.status_code == 200
    priv_data = res_priv.json()["data"]
    assert priv_data["is_restricted"] is True
    assert priv_data["level"] is None
    assert priv_data["power_score"] is None

    # FRIENDS_ONLY restricted before friendship, visible after
    res_fr_before = client.get(f"/api/v1/players/{carol_id}", headers=_auth(alice))
    assert res_fr_before.json()["data"]["is_restricted"] is True

    req_res = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(carol_id)},
        headers=_auth(alice),
    )
    assert req_res.status_code == 201
    req_id = req_res.json()["data"]["id"]
    assert (
        client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(carol)).status_code
        == 200
    )

    res_fr_after = client.get(f"/api/v1/players/{carol_id}", headers=_auth(alice))
    assert res_fr_after.json()["data"]["is_restricted"] is False
    assert res_fr_after.json()["data"]["level"] == 5

    # Search pagination excludes inactive users and PRIVATE profiles from discovery
    search_res = client.get("/api/v1/players?page=1&page_size=2", headers=_auth(alice))
    assert search_res.status_code == 200
    usernames = {item["username"] for item in search_res.json()["data"]["items"]}
    assert "ghost_user" not in usernames
    assert "bob_priv" not in usernames
    assert usernames == {"alice_disc", "carol_fr"}
    assert search_res.json()["data"]["pagination"]["total"] == 2

    # Update privacy settings
    upd = client.patch(
        "/api/v1/players/me/privacy",
        json={"profile_visibility": "FRIENDS_ONLY", "bio": "Shadow Monarch"},
        headers=_auth(alice),
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["profile_visibility"] == "FRIENDS_ONLY"
    assert upd.json()["data"]["bio"] == "Shadow Monarch"


def test_friendship_lifecycle_idempotency_auth_and_outbox(social_env, monkeypatch):
    client, factory = social_env
    monkeypatch.setattr(settings, "OUTBOX_ENABLED", True)

    with factory() as db:
        alice = _create_hunter(db, "alice_fr")
        bob = _create_hunter(db, "bob_fr")
        eve = _create_hunter(db, "eve_fr")
        alice_id, bob_id = alice.id, bob.id

    # Self-request rejected
    assert (
        client.post(
            "/api/v1/friends/requests",
            json={"recipient_id": str(alice_id)},
            headers=_auth(alice),
        ).status_code
        == 422
    )

    # Idempotent send
    r1 = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(bob_id), "idempotency_key": "fr-key-1"},
        headers=_auth(alice),
    )
    assert r1.status_code == 201
    req_id = r1.json()["data"]["id"]

    r1_dup = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(bob_id), "idempotency_key": "fr-key-1"},
        headers=_auth(alice),
    )
    assert r1_dup.status_code == 201
    assert r1_dup.json()["data"]["id"] == req_id

    # Conflicting idempotency key rejected
    r_conflict = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(eve.id), "idempotency_key": "fr-key-1"},
        headers=_auth(alice),
    )
    assert r_conflict.status_code == 409

    # Duplicate pending request prevented
    r_dup = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(bob_id)},
        headers=_auth(alice),
    )
    assert r_dup.status_code == 409

    # Unauthorized accept/reject/cancel rejected
    assert (
        client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(alice)).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(eve)).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/friends/requests/{req_id}/cancel", headers=_auth(bob)).status_code
        == 403
    )

    # Incoming & outgoing listings
    assert len(client.get("/api/v1/friends/requests/incoming", headers=_auth(bob)).json()["data"]["items"]) == 1
    assert len(client.get("/api/v1/friends/requests/outgoing", headers=_auth(alice)).json()["data"]["items"]) == 1

    # Bob accepts -> canonical Friendship created
    acc = client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(bob))
    assert acc.status_code == 200
    assert acc.json()["data"]["status"] == "ACCEPTED"

    # Second accept rejected
    assert (
        client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(bob)).status_code
        == 409
    )

    # Both see each other in friends list
    assert len(client.get("/api/v1/friends", headers=_auth(alice)).json()["data"]["items"]) == 1
    assert len(client.get("/api/v1/friends", headers=_auth(bob)).json()["data"]["items"]) == 1

    # Remove friendship
    rem = client.delete(f"/api/v1/friends/{bob_id}", headers=_auth(alice))
    assert rem.status_code == 200
    assert len(client.get("/api/v1/friends", headers=_auth(alice)).json()["data"]["items"]) == 0

    # Verify atomic outbox events persisted
    with factory() as db:
        ev_types = {e.event_type for e in db.execute(select(OutboxEvent)).scalars().all()}
        assert EventType.FRIEND_REQUEST_CREATED.value in ev_types
        assert EventType.FRIEND_REQUEST_ACCEPTED.value in ev_types
        assert EventType.FRIENDSHIP_REMOVED.value in ev_types


def test_blocking_enforces_privacy_friendships_and_guild_policy(social_env):
    client, factory = social_env
    with factory() as db:
        alice = _create_hunter(db, "alice_blk")
        bob = _create_hunter(db, "bob_blk")
        alice_id, bob_id = alice.id, bob.id

    # Make them friends first
    req_id = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(bob_id)},
        headers=_auth(alice),
    ).json()["data"]["id"]
    client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(bob))

    # Alice creates a public guild & invites a scenario after block
    guild_id = client.post(
        "/api/v1/guilds",
        json={"name": "BlockTestGuild", "tag": "BTG", "visibility": "PUBLIC"},
        headers=_auth(alice),
    ).json()["data"]["id"]

    # Self-block rejected
    assert (
        client.post("/api/v1/blocks", json={"blocked_id": str(alice_id)}, headers=_auth(alice)).status_code
        == 422
    )

    # Alice blocks Bob -> friendship removed, duplicate block 409
    blk = client.post("/api/v1/blocks", json={"blocked_id": str(bob_id)}, headers=_auth(alice))
    assert blk.status_code == 201
    assert (
        client.post("/api/v1/blocks", json={"blocked_id": str(bob_id)}, headers=_auth(alice)).status_code
        == 409
    )
    assert len(client.get("/api/v1/friends", headers=_auth(alice)).json()["data"]["items"]) == 0
    assert len(client.get("/api/v1/blocks", headers=_auth(alice)).json()["data"]["items"]) == 1

    # Blocked user cannot view blocker profile (generic 404), send friend req, or join blocker's guild
    assert client.get(f"/api/v1/players/{alice_id}", headers=_auth(bob)).status_code == 404
    assert (
        client.post(
            "/api/v1/friends/requests",
            json={"recipient_id": str(alice_id)},
            headers=_auth(bob),
        ).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/guilds/{guild_id}/join", headers=_auth(bob)).status_code == 403
    )
    assert (
        client.post(
            f"/api/v1/guilds/{guild_id}/invitations",
            json={"invitee_id": str(bob_id)},
            headers=_auth(alice),
        ).status_code
        == 403
    )

    # Unblock restores ability
    assert client.delete(f"/api/v1/blocks/{bob_id}", headers=_auth(alice)).status_code == 200
    assert client.post(f"/api/v1/guilds/{guild_id}/join", headers=_auth(bob)).status_code == 200


def test_guild_lifecycle_roles_leadership_transfer_expiration_and_deletion(social_env):
    client, factory = social_env
    with factory() as db:
        leader = _create_hunter(db, "g_leader")
        officer = _create_hunter(db, "g_officer")
        member = _create_hunter(db, "g_member")
        extra = _create_hunter(db, "g_extra")
        outsider = _create_hunter(db, "g_outsider")
        leader_id, officer_id, member_id, extra_id = leader.id, officer.id, member.id, extra.id

    # Create guild with max_members=3
    g_res = client.post(
        "/api/v1/guilds",
        json={
            "name": "Ahjin Guild",
            "tag": "AHJ",
            "visibility": "PUBLIC",
            "max_members": 3,
        },
        headers=_auth(leader),
    )
    assert g_res.status_code == 201
    guild_id = uuid.UUID(g_res.json()["data"]["id"])

    # Duplicate guild name/tag rejected
    assert (
        client.post(
            "/api/v1/guilds",
            json={"name": "Ahjin Guild", "tag": "NEW"},
            headers=_auth(outsider),
        ).status_code
        == 409
    )

    # Officer & member join -> guild now full (3/3)
    assert client.post(f"/api/v1/guilds/{guild_id}/join", headers=_auth(officer)).status_code == 200
    assert client.post(f"/api/v1/guilds/{guild_id}/join", headers=_auth(member)).status_code == 200
    assert client.post(f"/api/v1/guilds/{guild_id}/join", headers=_auth(extra)).status_code == 409

    # Leader promotes officer; member cannot promote
    assert (
        client.patch(
            f"/api/v1/guilds/{guild_id}/members/{officer_id}/role",
            json={"role": "OFFICER"},
            headers=_auth(member),
        ).status_code
        == 403
    )
    role_res = client.patch(
        f"/api/v1/guilds/{guild_id}/members/{officer_id}/role",
        json={"role": "OFFICER"},
        headers=_auth(leader),
    )
    assert role_res.status_code == 200
    assert role_res.json()["data"]["role"] == "OFFICER"

    # Officer cannot kick leader; leader cannot leave without transfer/disband
    assert (
        client.delete(f"/api/v1/guilds/{guild_id}/members/{leader_id}", headers=_auth(officer)).status_code
        == 403
    )
    assert client.post(f"/api/v1/guilds/{guild_id}/leave", headers=_auth(leader)).status_code == 409

    # Atomic leadership transfer from leader -> officer
    tr_res = client.post(
        f"/api/v1/guilds/{guild_id}/transfer-leadership",
        json={"new_leader_id": str(officer_id)},
        headers=_auth(leader),
    )
    assert tr_res.status_code == 200
    assert tr_res.json()["data"]["leader_id"] == str(officer_id)

    # Old leader is now OFFICER and can leave safely
    assert client.post(f"/api/v1/guilds/{guild_id}/leave", headers=_auth(leader)).status_code == 200

    # Officer (now leader) invites extra -> test expiration
    with factory() as db:
        inv = GuildService().invite_player(
            SQLAlchemyUnitOfWork(db),
            guild_id=guild_id,
            inviter_id=officer_id,
            invitee_id=extra_id,
            expires_in_hours=1,
        )
        inv_id = inv.id

    with factory() as db:
        future = datetime.now(timezone.utc) + timedelta(hours=2)
        expired_count = GuildService().expire_due_invitations(SQLAlchemyUnitOfWork(db), now=future)
        assert expired_count == 1
        with pytest.raises(ConflictException):
            GuildService().accept_invitation(SQLAlchemyUnitOfWork(db), inv_id, extra_id)

    # Re-invite and accept works
    inv2_res = client.post(
        f"/api/v1/guilds/{guild_id}/invitations",
        json={"invitee_id": str(extra_id)},
        headers=_auth(officer),
    )
    assert inv2_res.status_code == 201
    inv2_id = inv2_res.json()["data"]["id"]
    assert (
        client.post(f"/api/v1/guilds/invitations/{inv2_id}/accept", headers=_auth(extra)).status_code
        == 200
    )

    # Account deletion of current leader automatically promotes remaining member (member_id)
    with factory() as db:
        AccountDeletionService().delete_account(SQLAlchemyUnitOfWork(db), officer_id)
    with factory() as db:
        g = db.get(Guild, guild_id)
        assert g is not None and not g.is_disbanded
        assert g.leader_id == member_id
        leaders = db.execute(
            select(GuildMembership).where(
                GuildMembership.guild_id == guild_id,
                GuildMembership.role == GuildRole.LEADER,
            )
        ).scalars().all()
        assert len(leaders) == 1

    # Disband by new leader
    dis = client.post(f"/api/v1/guilds/{guild_id}/disband", headers=_auth(member))
    assert dis.status_code == 200
    assert dis.json()["data"]["is_disbanded"] is True


def test_concurrent_friend_request_accept_creates_single_friendship(tmp_path: Path):
    db_file = tmp_path / "conc_friends.db"
    eng = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(eng, "connect")
    def _set_fk(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False)
    try:
        with factory() as db:
            alice = _create_hunter(db, "conc_a")
            bob = _create_hunter(db, "conc_b")
            req = SocialService().send_friend_request(
                SQLAlchemyUnitOfWork(db), alice.id, bob.id
            )
            req_id, bob_id = req.id, bob.id

        def _accept(_i: int) -> str:
            with factory() as db:
                try:
                    SocialService().accept_friend_request(
                        SQLAlchemyUnitOfWork(db), req_id, bob_id
                    )
                    return "accepted"
                except (ConflictException, ForbiddenException):
                    return "conflict"

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_accept, range(4)))
        assert results.count("accepted") == 1
        with factory() as db:
            assert len(db.execute(select(Friendship)).scalars().all()) == 1
            fr = db.get(FriendRequest, req_id)
            assert fr is not None and fr.status == FriendRequestStatus.ACCEPTED
    finally:
        eng.dispose()


def test_sqlite_migration_0009_upgrade_and_safe_downgrade_guard(tmp_path):
    db_file = tmp_path / "mig0009.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0008_historical_retention_fks")
    command.upgrade(cfg, "0009_add_social_and_guilds")

    eng = create_engine(db_url)
    factory = sessionmaker(bind=eng)
    try:
        # Empty social tables downgrade cleanly
        command.downgrade(cfg, "0008_historical_retention_fks")
        command.upgrade(cfg, "0009_add_social_and_guilds")

        # Insert a guild -> downgrade MUST abort to protect data
        with factory() as db:
            u = _create_hunter(db, "mig_leader")
            GuildService().create_guild(
                SQLAlchemyUnitOfWork(db), u.id, "GuardGuild", "GRD"
            )
            # Duplicate canonical friendship constraint fails cleanly
            u2 = _create_hunter(db, "mig_other")
            low, high = (u.id, u2.id) if u.id < u2.id else (u2.id, u.id)
            db.add(Friendship(user_low_id=low, user_high_id=high))
            db.commit()
            db.add(Friendship(user_low_id=low, user_high_id=high))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

        with pytest.raises(RuntimeError, match="Cannot safely downgrade 0009_add_social_and_guilds"):
            command.downgrade(cfg, "0008_historical_retention_fks")
    finally:
        eng.dispose()
