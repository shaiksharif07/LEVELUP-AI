"""Comprehensive tests for Sprint 7 Module 5: Social Notifications & Activity Feed."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from alembic import command
from app.api.deps import get_db
from app.core.config import settings
from app.core.database import Base
from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.core.events.subscribers.notification_subscriber import (
    register_notification_subscriber,
)
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token
from app.main import app
from app.models.activity import ActivityEvent
from app.models.outbox import OutboxEvent
from app.models.social import ProfileVisibility
from app.models.user import Notification, Profile, User, UserRole
from app.services.notification_service import NotificationService
from app.services.outbox_relay_service import OutboxRelayService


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
def notif_env():
    engine = _make_engine()
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    reset_rate_limits()
    register_notification_subscriber()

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
    visibility: ProfileVisibility = ProfileVisibility.PUBLIC,
    role: UserRole = UserRole.PLAYER,
) -> User:
    u = User(
        username=username,
        email=f"{username}@levelup.ai",
        hashed_password="hashed_value",
        is_active=is_active,
        role=role,
    )
    db.add(u)
    db.flush()
    db.add(
        Profile(
            user_id=u.id,
            level=5,
            power_score=500,
            profile_visibility=visibility.value,
        )
    )
    db.commit()
    db.refresh(u)
    return u


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user.id), user.role.value)}"}


def test_notification_inbox_read_archive_delete_and_unread_count(notif_env, monkeypatch):
    client, factory = notif_env
    monkeypatch.setattr(settings, "OUTBOX_ENABLED", True)

    with factory() as db:
        alice = _create_hunter(db, "notif_alice")
        bob = _create_hunter(db, "notif_bob")
        alice_id, bob_id = alice.id, bob.id

    # Alice sends friend request -> enqueued in outbox
    req_res = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(bob_id)},
        headers=_auth(alice),
    )
    assert req_res.status_code == 201
    req_id = req_res.json()["data"]["id"]

    # Relay processes outbox -> Bob gets 1 SOCIAL notification
    with factory() as db:
        stats = OutboxRelayService().process_batch(db)
        assert stats["published"] == 1

    unread_res = client.get("/api/v1/notifications/unread-count", headers=_auth(bob))
    assert unread_res.status_code == 200
    assert unread_res.json()["data"]["unread_count"] == 1

    inbox = client.get("/api/v1/notifications?category=SOCIAL", headers=_auth(bob))
    assert inbox.status_code == 200
    items = inbox.json()["data"]["items"]
    assert len(items) == 1
    notif_id = items[0]["id"]
    assert items[0]["is_read"] is False
    assert "source_event_id" not in items[0]

    # Alice cannot read or delete Bob's notification (object-level isolation)
    assert client.post(f"/api/v1/notifications/{notif_id}/read", headers=_auth(alice)).status_code == 404
    assert client.delete(f"/api/v1/notifications/{notif_id}", headers=_auth(alice)).status_code == 404

    # Bob marks individual notification read -> unread becomes 0
    read_res = client.post(f"/api/v1/notifications/{notif_id}/read", headers=_auth(bob))
    assert read_res.status_code == 200
    assert read_res.json()["data"]["is_read"] is True
    assert read_res.json()["data"]["read_at"] is not None
    assert client.get("/api/v1/notifications/unread-count", headers=_auth(bob)).json()["data"]["unread_count"] == 0

    # Bob accepts -> Alice gets notification, Bob marks archive & delete
    assert client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(bob)).status_code == 200
    with factory() as db:
        OutboxRelayService().process_batch(db)

    assert client.get("/api/v1/notifications/unread-count", headers=_auth(alice)).json()["data"]["unread_count"] == 1
    ra = client.post("/api/v1/notifications/read-all", headers=_auth(alice))
    assert ra.status_code == 200
    assert ra.json()["data"]["updated_count"] == 1

    # Archive hides from default inbox, visible with include_archived=true
    arch = client.post(f"/api/v1/notifications/{notif_id}/archive", headers=_auth(bob))
    assert arch.status_code == 200
    assert arch.json()["data"]["is_archived"] is True
    assert len(client.get("/api/v1/notifications", headers=_auth(bob)).json()["data"]["items"]) == 0
    assert (
        len(client.get("/api/v1/notifications?include_archived=true", headers=_auth(bob)).json()["data"]["items"])
        == 1
    )

    # Delete removes row permanently
    assert client.delete(f"/api/v1/notifications/{notif_id}", headers=_auth(bob)).status_code == 200
    assert (
        len(client.get("/api/v1/notifications?include_archived=true", headers=_auth(bob)).json()["data"]["items"])
        == 0
    )

    # Confirm Alice's friend_id remained unused-warning-free
    assert alice_id != bob_id


def test_guild_notifications_outbox_duplicate_replay_and_disband(notif_env, monkeypatch):
    client, factory = notif_env
    monkeypatch.setattr(settings, "OUTBOX_ENABLED", True)

    with factory() as db:
        leader = _create_hunter(db, "g_n_leader")
        member = _create_hunter(db, "g_n_member")
        other = _create_hunter(db, "g_n_other")
        leader_id, member_id, other_id = leader.id, member.id, other.id

    guild_id = client.post(
        "/api/v1/guilds",
        json={"name": "NotifGuild", "tag": "NFG", "visibility": "PUBLIC"},
        headers=_auth(leader),
    ).json()["data"]["id"]

    # Invite member, accept, promote, transfer leadership, disband
    inv_id = client.post(
        f"/api/v1/guilds/{guild_id}/invitations",
        json={"invitee_id": str(member_id)},
        headers=_auth(leader),
    ).json()["data"]["id"]
    with factory() as db:
        OutboxRelayService().process_batch(db)
    assert client.post(f"/api/v1/guilds/invitations/{inv_id}/accept", headers=_auth(member)).status_code == 200
    assert client.post(f"/api/v1/guilds/{guild_id}/join", headers=_auth(other)).status_code == 200
    assert (
        client.patch(
            f"/api/v1/guilds/{guild_id}/members/{member_id}/role",
            json={"role": "OFFICER"},
            headers=_auth(leader),
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/guilds/{guild_id}/transfer-leadership",
            json={"new_leader_id": str(member_id)},
            headers=_auth(leader),
        ).status_code
        == 200
    )
    assert client.post(f"/api/v1/guilds/{guild_id}/disband", headers=_auth(member)).status_code == 200

    # Drain outbox and capture one event for duplicate replay simulation (worker restart)
    with factory() as db:
        OutboxRelayService().process_batch(db)
        all_outbox = db.execute(select(OutboxEvent)).scalars().all()
        assert len(all_outbox) >= 6
        count_before = len(db.execute(select(Notification)).scalars().all())
        act_before = len(db.execute(select(ActivityEvent)).scalars().all())

        # Re-publish every outbox event a second time -> ZERO duplicates!
        relay = OutboxRelayService()
        for rec in all_outbox:
            event_bus.publish(db, relay.reconstruct_event(rec))
        db.commit()

        assert len(db.execute(select(Notification)).scalars().all()) == count_before
        assert len(db.execute(select(ActivityEvent)).scalars().all()) == act_before

    # Verify member got invite, role change, leadership transfer; other got disbanded notice
    member_events = {
        n["event_type"]
        for n in client.get("/api/v1/notifications?category=GUILD", headers=_auth(member)).json()["data"]["items"]
    }
    assert EventType.GUILD_INVITATION_CREATED.value in member_events
    assert EventType.GUILD_MEMBERSHIP_CHANGED.value in member_events
    assert EventType.GUILD_LEADERSHIP_TRANSFERRED.value in member_events

    other_events = {
        n["event_type"]
        for n in client.get("/api/v1/notifications?category=GUILD", headers=_auth(other)).json()["data"]["items"]
    }
    assert EventType.GUILD_DISBANDED.value in other_events
    assert leader_id != other_id


def test_activity_feed_privacy_blocking_and_progression_milestones(notif_env, monkeypatch):
    client, factory = notif_env
    monkeypatch.setattr(settings, "OUTBOX_ENABLED", False)

    with factory() as db:
        pub = _create_hunter(db, "act_pub", visibility=ProfileVisibility.PUBLIC)
        fr = _create_hunter(db, "act_fr", visibility=ProfileVisibility.FRIENDS_ONLY)
        priv = _create_hunter(db, "act_priv", visibility=ProfileVisibility.PRIVATE)
        viewer = _create_hunter(db, "act_viewer")
        pub_id, fr_id, priv_id = pub.id, fr.id, priv.id

    # Emit progression milestones directly on event bus
    with factory() as db:
        for uid, lvl in ((pub_id, 10), (fr_id, 20), (priv_id, 30)):
            event_bus.publish(
                db,
                DomainEvent(
                    event_type=EventType.LEVEL_UP,
                    user_id=uid,
                    source="test",
                    data={"new_level": lvl, "outbox_event_id": f"lvl-{uid}"},
                ),
            )
        db.commit()

    # Viewer sees ONLY public activity before befriending fr
    feed = client.get("/api/v1/activity", headers=_auth(viewer))
    assert feed.status_code == 200
    actors = {i["actor_username"] for i in feed.json()["data"]["items"]}
    assert actors == {"act_pub"}

    # Private player activity hidden from stranger
    priv_feed = client.get(f"/api/v1/activity/players/{priv_id}", headers=_auth(viewer))
    assert priv_feed.status_code == 200
    assert priv_feed.json()["data"]["items"] == []

    # Become friends with fr -> now sees fr's activity too
    req_id = client.post(
        "/api/v1/friends/requests",
        json={"recipient_id": str(fr_id)},
        headers=_auth(viewer),
    ).json()["data"]["id"]
    client.post(f"/api/v1/friends/requests/{req_id}/accept", headers=_auth(fr))
    actors_after = {
        i["actor_username"]
        for i in client.get("/api/v1/activity", headers=_auth(viewer)).json()["data"]["items"]
    }
    assert "act_pub" in actors_after
    assert "act_fr" in actors_after
    assert "act_priv" not in actors_after

    # Block pub -> pub's activity immediately disappears & player endpoint returns 404
    assert client.post("/api/v1/blocks", json={"blocked_id": str(pub_id)}, headers=_auth(viewer)).status_code == 201
    actors_blocked = {
        i["actor_username"]
        for i in client.get("/api/v1/activity", headers=_auth(viewer)).json()["data"]["items"]
    }
    assert "act_pub" not in actors_blocked
    assert client.get(f"/api/v1/activity/players/{pub_id}", headers=_auth(viewer)).status_code == 404


def test_concurrent_duplicate_notification_creation_sqlite_file(tmp_path: Path):
    db_file = tmp_path / "notif_conc.db"
    eng = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng, autocommit=False, autoflush=False)
    try:
        with factory() as db:
            u = _create_hunter(db, "conc_notif")
            uid = u.id
        src = f"dup-{uuid.uuid4().hex}"

        def _deliver(_i: int) -> bool:
            with factory() as s:
                res = NotificationService().create_notification_idempotent(
                    s,
                    user_id=uid,
                    title="Dup Test",
                    message="Only once",
                    category="SOCIAL",
                    event_type="friend_request_created",
                    source_event_id=src,
                )
                s.commit()
                return res is not None

        with ThreadPoolExecutor(max_workers=4) as pool:
            flags = list(pool.map(_deliver, range(4)))
        assert flags.count(True) == 1
        with factory() as db:
            assert len(db.execute(select(Notification)).scalars().all()) == 1
    finally:
        eng.dispose()


def test_sqlite_migration_0010_upgrade_and_safe_downgrade_guard(tmp_path: Path):
    db_file = tmp_path / "mig0010.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0009_add_social_and_guilds")
    command.upgrade(cfg, "0010_add_notifications_and_activity")

    # Empty tables downgrade cleanly
    command.downgrade(cfg, "0009_add_social_and_guilds")
    command.upgrade(cfg, "0010_add_notifications_and_activity")

    eng = create_engine(db_url)
    factory = sessionmaker(bind=eng)
    try:
        with factory() as db:
            u = _create_hunter(db, "m10_u")
            NotificationService().create_notification_idempotent(
                db,
                user_id=u.id,
                title="Guard",
                message="Keep me",
                category="SOCIAL",
                source_event_id="guard-src-1",
            )
            db.commit()

        with pytest.raises(
            RuntimeError, match="Cannot safely downgrade 0010_add_notifications_and_activity"
        ):
            command.downgrade(cfg, "0009_add_social_and_guilds")
    finally:
        eng.dispose()
