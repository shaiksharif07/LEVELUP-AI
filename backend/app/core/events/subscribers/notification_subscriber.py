"""Unified idempotent Notification & Activity Feed subscriber (Sprint 7 Module 5)."""

import logging
import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.models.activity import ActivityCategory, NotificationCategory
from app.models.dungeon import DungeonRaid
from app.models.social import Guild
from app.models.user import User
from app.services.activity_service import ActivityService
from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)

_notification_service = NotificationService()
_activity_service = ActivityService()


def _parse_uuid(value: object) -> Optional[uuid.UUID]:
    if not value:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def _source_key(event: DomainEvent, suffix: str | None = None) -> Optional[str]:
    base = event.data.get("outbox_event_id")
    if not base:
        return None
    return f"{base}:{suffix}"[:128] if suffix else str(base)[:128]


def _handle_social_and_guild(db: Session, event: DomainEvent) -> None:
    evt = event.event_type
    data = event.data or {}
    actor_id = event.user_id
    outbox_id = data.get("outbox_event_id")

    if evt == EventType.FRIEND_REQUEST_CREATED:
        recipient_id = _parse_uuid(data.get("recipient_id"))
        if recipient_id is None:
            return
        _notification_service.create_notification_idempotent(
            db,
            user_id=recipient_id,
            title="New Friend Request",
            message="A hunter has sent you a friend request.",
            category=NotificationCategory.SOCIAL.value,
            event_type=evt.value,
            actor_id=actor_id,
            payload={"request_id": data.get("request_id")},
            source_event_id=_source_key(event),
            respect_blocks=True,
        )

    elif evt == EventType.FRIEND_REQUEST_ACCEPTED:
        sender_id = _parse_uuid(data.get("sender_id"))
        if sender_id is not None:
            _notification_service.create_notification_idempotent(
                db,
                user_id=sender_id,
                title="Friend Request Accepted",
                message="Your friend request was accepted.",
                category=NotificationCategory.SOCIAL.value,
                event_type=evt.value,
                actor_id=actor_id,
                payload={"request_id": data.get("request_id")},
                source_event_id=_source_key(event),
                respect_blocks=True,
            )
        _activity_service.record_activity_idempotent(
            db,
            actor_id=actor_id,
            category=ActivityCategory.SOCIAL.value,
            event_type=evt.value,
            summary="Formed a new friendship alliance.",
            payload={"friend_id": str(sender_id)} if sender_id else None,
            source_event_id=str(outbox_id) if outbox_id else None,
        )

    elif evt == EventType.GUILD_INVITATION_CREATED:
        invitee_id = _parse_uuid(data.get("invitee_id"))
        guild_id = _parse_uuid(data.get("guild_id"))
        if invitee_id is None:
            return
        guild = db.get(Guild, guild_id) if guild_id else None
        g_name = guild.name if guild else "a guild"
        _notification_service.create_notification_idempotent(
            db,
            user_id=invitee_id,
            title="Guild Invitation",
            message=f"You have been invited to join '{g_name}'.",
            category=NotificationCategory.GUILD.value,
            event_type=evt.value,
            actor_id=actor_id,
            payload={
                "invitation_id": data.get("invitation_id"),
                "guild_id": data.get("guild_id"),
                "guild_name": g_name,
            },
            source_event_id=_source_key(event),
            respect_blocks=True,
        )

    elif evt == EventType.GUILD_INVITATION_ACCEPTED:
        guild_id = _parse_uuid(data.get("guild_id"))
        guild = db.get(Guild, guild_id) if guild_id else None
        g_name = guild.name if guild else "Guild"
        if guild is not None and guild.leader_id is not None and guild.leader_id != actor_id:
            _notification_service.create_notification_idempotent(
                db,
                user_id=guild.leader_id,
                title="New Guild Member",
                message=f"A hunter accepted their invitation to join '{g_name}'.",
                category=NotificationCategory.GUILD.value,
                event_type=evt.value,
                actor_id=actor_id,
                payload={"guild_id": str(guild.id), "guild_name": g_name},
                source_event_id=_source_key(event),
                respect_blocks=True,
            )
        _activity_service.record_activity_idempotent(
            db,
            actor_id=actor_id,
            guild_id=guild_id,
            category=ActivityCategory.GUILD.value,
            event_type=evt.value,
            summary=f"Joined guild '{g_name}'.",
            payload={"guild_id": data.get("guild_id"), "guild_name": g_name},
            source_event_id=str(outbox_id) if outbox_id else None,
        )

    elif evt == EventType.GUILD_MEMBERSHIP_CHANGED:
        guild_id = _parse_uuid(data.get("guild_id"))
        member_id = _parse_uuid(data.get("member_id"))
        action = str(data.get("action") or "")
        guild = db.get(Guild, guild_id) if guild_id else None
        g_name = guild.name if guild else "Guild"

        if action == "joined":
            if guild is not None and guild.leader_id is not None and guild.leader_id != member_id:
                _notification_service.create_notification_idempotent(
                    db,
                    user_id=guild.leader_id,
                    title="New Guild Member",
                    message=f"A hunter joined '{g_name}'.",
                    category=NotificationCategory.GUILD.value,
                    event_type=evt.value,
                    actor_id=actor_id,
                    payload={"guild_id": data.get("guild_id"), "action": action},
                    source_event_id=_source_key(event),
                )
            _activity_service.record_activity_idempotent(
                db,
                actor_id=member_id or actor_id,
                guild_id=guild_id,
                category=ActivityCategory.GUILD.value,
                event_type=evt.value,
                summary=f"Joined guild '{g_name}'.",
                payload={"guild_id": data.get("guild_id"), "action": action},
                source_event_id=str(outbox_id) if outbox_id else None,
            )
        elif action == "left":
            if guild is not None and guild.leader_id is not None and guild.leader_id != member_id:
                _notification_service.create_notification_idempotent(
                    db,
                    user_id=guild.leader_id,
                    title="Guild Member Left",
                    message=f"A member has left '{g_name}'.",
                    category=NotificationCategory.GUILD.value,
                    event_type=evt.value,
                    actor_id=actor_id,
                    payload={"guild_id": data.get("guild_id"), "action": action},
                    source_event_id=_source_key(event),
                )
        elif action == "kicked" and member_id is not None:
            _notification_service.create_notification_idempotent(
                db,
                user_id=member_id,
                title="Removed from Guild",
                message=f"You have been removed from '{g_name}'.",
                category=NotificationCategory.GUILD.value,
                event_type=evt.value,
                actor_id=actor_id,
                payload={"guild_id": data.get("guild_id"), "action": action},
                source_event_id=_source_key(event),
            )
        elif action == "role_changed" and member_id is not None:
            new_role = str(data.get("new_role") or "MEMBER")
            _notification_service.create_notification_idempotent(
                db,
                user_id=member_id,
                title="Guild Role Updated",
                message=f"Your role in '{g_name}' was changed to {new_role}.",
                category=NotificationCategory.GUILD.value,
                event_type=evt.value,
                actor_id=actor_id,
                payload={
                    "guild_id": data.get("guild_id"),
                    "action": action,
                    "old_role": data.get("old_role"),
                    "new_role": new_role,
                },
                source_event_id=_source_key(event),
            )
            _activity_service.record_activity_idempotent(
                db,
                actor_id=member_id,
                guild_id=guild_id,
                category=ActivityCategory.GUILD.value,
                event_type=evt.value,
                summary=f"Role updated to {new_role} in '{g_name}'.",
                payload={"guild_id": data.get("guild_id"), "new_role": new_role},
                source_event_id=str(outbox_id) if outbox_id else None,
            )

    elif evt == EventType.GUILD_LEADERSHIP_TRANSFERRED:
        guild_id = _parse_uuid(data.get("guild_id"))
        new_leader_id = _parse_uuid(data.get("new_leader_id"))
        guild = db.get(Guild, guild_id) if guild_id else None
        g_name = guild.name if guild else "Guild"
        if new_leader_id is not None:
            _notification_service.create_notification_idempotent(
                db,
                user_id=new_leader_id,
                title="Guild Leadership Transferred",
                message=f"You are now the leader of '{g_name}'.",
                category=NotificationCategory.GUILD.value,
                event_type=evt.value,
                actor_id=actor_id,
                payload={"guild_id": data.get("guild_id")},
                source_event_id=_source_key(event),
            )
        _activity_service.record_activity_idempotent(
            db,
            actor_id=new_leader_id or actor_id,
            guild_id=guild_id,
            category=ActivityCategory.GUILD.value,
            event_type=evt.value,
            summary=f"Assumed leadership of guild '{g_name}'.",
            payload={"guild_id": data.get("guild_id")},
            source_event_id=str(outbox_id) if outbox_id else None,
        )

    elif evt == EventType.GUILD_DISBANDED:
        guild_id = _parse_uuid(data.get("guild_id"))
        guild = db.get(Guild, guild_id) if guild_id else None
        g_name = str(data.get("guild_name") or (guild.name if guild else "Guild"))
        raw_members = data.get("member_ids") or []
        member_uuids = [
            uid for m in raw_members if (uid := _parse_uuid(m)) is not None and uid != actor_id
        ]
        # Bulk fetch active member IDs in a single query (avoid N+1)
        if member_uuids:
            active_ids = list(
                db.execute(
                    select(User.id).where(
                        User.id.in_(member_uuids), User.is_active.is_(True)
                    )
                )
                .scalars()
                .all()
            )
            for uid in active_ids:
                _notification_service.notification_repo.create_idempotent(
                    db,
                    user_id=uid,
                    title="Guild Disbanded",
                    message=f"Guild '{g_name}' has been disbanded.",
                    category=NotificationCategory.GUILD.value,
                    event_type=evt.value,
                    actor_id=actor_id,
                    payload={"guild_id": data.get("guild_id"), "guild_name": g_name},
                    source_event_id=_source_key(event, suffix=str(uid)),
                )
        _activity_service.record_activity_idempotent(
            db,
            actor_id=actor_id,
            guild_id=guild_id,
            category=ActivityCategory.GUILD.value,
            event_type=evt.value,
            summary=f"Disbanded guild '{g_name}'.",
            payload={"guild_id": data.get("guild_id"), "guild_name": g_name},
            source_event_id=str(outbox_id) if outbox_id else None,
        )


def handle_notification_events(db: Session, event: DomainEvent) -> None:
    """Subscribes to progression, dungeon, social, and guild events idempotently."""
    evt = event.event_type

    if evt in (
        EventType.FRIEND_REQUEST_CREATED,
        EventType.FRIEND_REQUEST_ACCEPTED,
        EventType.GUILD_INVITATION_CREATED,
        EventType.GUILD_INVITATION_ACCEPTED,
        EventType.GUILD_MEMBERSHIP_CHANGED,
        EventType.GUILD_LEADERSHIP_TRANSFERRED,
        EventType.GUILD_DISBANDED,
    ):
        _handle_social_and_guild(db, event)
        return

    title = "System Window"
    message = ""
    category = NotificationCategory.SYSTEM.value
    activity_summary: Optional[str] = None
    outbox_id = event.data.get("outbox_event_id")

    if evt == EventType.LEVEL_UP:
        new_lvl = event.data.get("new_level", 2)
        message = f"Congratulations! You have levelled up. Current Level: {new_lvl}."
        category = NotificationCategory.PROGRESSION.value
        activity_summary = f"Reached Level {new_lvl}."
    elif evt == EventType.ACHIEVEMENT_UNLOCKED:
        ach_name = event.data.get("achievement_name", "First Step")
        message = f"Achievement unlocked: '{ach_name}'! Reward points have been credited."
        category = NotificationCategory.PROGRESSION.value
        activity_summary = f"Unlocked achievement '{ach_name}'."
    elif evt == EventType.RANK_UP:
        new_rank = event.data.get("new_rank", "D")
        message = f"Hunter rank updated. You have ascended to {new_rank}-Rank!"
        category = NotificationCategory.PROGRESSION.value
        activity_summary = f"Ascended to {new_rank}-Rank."
    elif evt == EventType.DUNGEON_RAID_STARTED:
        title = "Gate Warning"
        category = NotificationCategory.DUNGEON.value
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                message = f"Warning: Entered {raid.instance.template.rank_requirement.value}-Rank Gate: '{raid.instance.template.title}'."
            else:
                message = "Warning: Entered Gate."
        else:
            message = "Warning: Entered Gate."
    elif evt == EventType.DUNGEON_RAID_REWARDED:
        title = "Gate Conquered"
        category = NotificationCategory.DUNGEON.value
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                message = f"Gate cleared: '{raid.instance.template.title}' boss '{raid.instance.template.boss_name}' defeated."
            else:
                message = "Gate cleared successfully."
        else:
            message = "Gate cleared successfully."
    elif evt == EventType.DUNGEON_RAID_FAILED:
        title = "Gate Escape"
        category = NotificationCategory.DUNGEON.value
        raid_id_str = event.data.get("raid_id")
        if raid_id_str:
            raid = db.get(DungeonRaid, uuid.UUID(raid_id_str))
            if raid:
                message = f"Raid failed: Escape from Gate '{raid.instance.template.title}' executed. Reason: {event.data.get('reason', 'Time Limit Exceeded')}."
            else:
                message = "Raid failed: Gate collapsed."
        else:
            message = "Raid failed: Gate collapsed."
    else:
        return

    _notification_service.create_notification_idempotent(
        db,
        user_id=event.user_id,
        title=title,
        message=message,
        category=category,
        event_type=evt.value,
        payload={
            k: v for k, v in event.data.items() if k != "outbox_event_id"
        }
        if event.data
        else None,
        source_event_id=_source_key(event),
    )

    if activity_summary is not None:
        _activity_service.record_activity_idempotent(
            db,
            actor_id=event.user_id,
            category=ActivityCategory.PROGRESSION.value,
            event_type=evt.value,
            summary=activity_summary,
            payload={
                k: v for k, v in event.data.items() if k != "outbox_event_id"
            }
            if event.data
            else None,
            source_event_id=str(outbox_id) if outbox_id else None,
        )


def register_notification_subscriber() -> None:
    event_bus.subscribe(EventType.LEVEL_UP, handle_notification_events)
    event_bus.subscribe(EventType.ACHIEVEMENT_UNLOCKED, handle_notification_events)
    event_bus.subscribe(EventType.RANK_UP, handle_notification_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_STARTED, handle_notification_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_REWARDED, handle_notification_events)
    event_bus.subscribe(EventType.DUNGEON_RAID_FAILED, handle_notification_events)
    event_bus.subscribe(EventType.FRIEND_REQUEST_CREATED, handle_notification_events)
    event_bus.subscribe(EventType.FRIEND_REQUEST_ACCEPTED, handle_notification_events)
    event_bus.subscribe(EventType.GUILD_INVITATION_CREATED, handle_notification_events)
    event_bus.subscribe(EventType.GUILD_INVITATION_ACCEPTED, handle_notification_events)
    event_bus.subscribe(EventType.GUILD_MEMBERSHIP_CHANGED, handle_notification_events)
    event_bus.subscribe(EventType.GUILD_LEADERSHIP_TRANSFERRED, handle_notification_events)
    event_bus.subscribe(EventType.GUILD_DISBANDED, handle_notification_events)
