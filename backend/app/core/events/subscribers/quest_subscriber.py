"""Event-driven, idempotent quest objective progression subscriber (Sprint 7 Module 6)."""

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.events.base_event import DomainEvent
from app.core.events.event_bus import event_bus
from app.core.events.event_types import EventType
from app.models.quest import (
    HunterQuest,
    ObjectiveType,
    QuestEventReceipt,
    QuestStatus,
)

logger = logging.getLogger(__name__)


def _record_event_receipt(
    db: Session, hunter_id: uuid.UUID, event_type: str, source_event_id: str
) -> bool:
    """Return True if this event has NOT been processed yet for this hunter."""
    clean_src = source_event_id[:128]
    existing = (
        db.execute(
            select(QuestEventReceipt.id).where(
                QuestEventReceipt.hunter_id == hunter_id,
                QuestEventReceipt.event_type == event_type,
                QuestEventReceipt.source_event_id == clean_src,
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return False
    try:
        with db.begin_nested():
            db.add(
                QuestEventReceipt(
                    hunter_id=hunter_id,
                    event_type=event_type[:80],
                    source_event_id=clean_src,
                )
            )
            db.flush()
        return True
    except IntegrityError:
        return False


def _advance_matching_objectives(
    db: Session,
    hunter_id: uuid.UUID,
    objective_type: ObjectiveType,
    *,
    target_key: Optional[str] = None,
    increment: int = 1,
    absolute_value: Optional[int] = None,
) -> int:
    """Advance active hunter quest objectives matching type/key; auto-complete parent quests."""
    now = datetime.now(timezone.utc)
    active_hqs = (
        db.execute(
            select(HunterQuest)
            .options(selectinload(HunterQuest.objectives))
            .where(
                HunterQuest.hunter_id == hunter_id,
                HunterQuest.status.in_([QuestStatus.ACCEPTED, QuestStatus.IN_PROGRESS]),
            )
        )
        .scalars()
        .all()
    )
    updated_count = 0
    for hq in active_hqs:
        expires_at = hq.expires_at
        if expires_at is not None:
            exp_utc = (
                expires_at.replace(tzinfo=timezone.utc)
                if expires_at.tzinfo is None
                else expires_at
            )
            if now > exp_utc:
                continue

        if not hq.objectives:
            continue

        touched = False
        for obj in hq.objectives:
            if obj.is_completed:
                continue
            if obj.objective_type != objective_type.value:
                continue
            if obj.target_key and target_key and obj.target_key.lower() != target_key.lower():
                continue
            if obj.target_key and not target_key:
                continue

            if absolute_value is not None:
                new_val = max(obj.current_value, min(obj.target_value, absolute_value))
            else:
                new_val = min(obj.target_value, obj.current_value + max(1, increment))

            if new_val != obj.current_value:
                obj.current_value = new_val
                touched = True
                updated_count += 1
                if obj.current_value >= obj.target_value:
                    obj.is_completed = True
                    obj.completed_at = now

        if touched:
            total_target = sum(o.target_value for o in hq.objectives)
            total_curr = sum(o.current_value for o in hq.objectives)
            hq.current_progress = total_curr
            hq.target_progress = max(1, total_target)
            hq.completion_percentage = round(
                min(100.0, (total_curr / hq.target_progress) * 100.0), 2
            )
            hq.last_updated = now
            if hq.status == QuestStatus.ACCEPTED:
                hq.status = QuestStatus.IN_PROGRESS
            if all(o.is_completed for o in hq.objectives):
                hq.status = QuestStatus.COMPLETED
                hq.completed_at = now

    if updated_count > 0:
        db.flush()
    return updated_count


def handle_quest_progression_event(db: Session, event: DomainEvent) -> None:
    """Process authoritative domain events to advance server-authoritative quest objectives."""
    evt = event.event_type
    data = event.data or {}
    hunter_id = event.user_id

    # Idempotency guard when event carries an outbox_event_id or explicit event_id
    source_id = data.get("outbox_event_id") or data.get("event_id")
    if source_id:
        if not _record_event_receipt(db, hunter_id, evt.value, str(source_id)):
            return

    if evt == EventType.ENEMY_DEFEATED:
        _advance_matching_objectives(
            db,
            hunter_id,
            ObjectiveType.KILL_ENEMY,
            target_key=str(data["enemy_code"]) if data.get("enemy_code") else None,
            increment=1,
        )
    elif evt == EventType.BOSS_DEFEATED:
        _advance_matching_objectives(
            db,
            hunter_id,
            ObjectiveType.DEFEAT_BOSS,
            target_key=str(data["boss_name"] or data.get("enemy_code"))
            if (data.get("boss_name") or data.get("enemy_code"))
            else None,
            increment=1,
        )
    elif evt == EventType.DUNGEON_RAID_COMPLETED:
        _advance_matching_objectives(
            db,
            hunter_id,
            ObjectiveType.COMPLETE_DUNGEON,
            target_key=str(data["dungeon_id"]) if data.get("dungeon_id") else None,
            increment=1,
        )
    elif evt == EventType.DUNGEON_RAID_REWARDED:
        _advance_matching_objectives(
            db,
            hunter_id,
            ObjectiveType.DEFEAT_BOSS,
            target_key=str(data["boss_name"]) if data.get("boss_name") else None,
            increment=1,
        )
    elif evt == EventType.LEVEL_UP:
        new_lvl = data.get("new_level")
        if isinstance(new_lvl, int) and new_lvl > 0:
            _advance_matching_objectives(
                db,
                hunter_id,
                ObjectiveType.REACH_LEVEL,
                absolute_value=new_lvl,
            )
    elif evt == EventType.QUEST_REWARDED:
        qid = data.get("quest_id")
        _advance_matching_objectives(
            db,
            hunter_id,
            ObjectiveType.COMPLETE_QUEST,
            target_key=str(qid) if qid else None,
            increment=1,
        )
    elif evt == EventType.ITEM_GRANTED:
        item_name = str(data.get("item_name")) if data.get("item_name") else None
        qty = int(data.get("quantity") or 1)
        _advance_matching_objectives(
            db,
            hunter_id,
            ObjectiveType.COLLECT_ITEM,
            target_key=item_name,
            increment=max(1, qty),
        )
        item_type = str(data.get("item_type") or "").lower()
        if item_type in ("weapon", "armor", "artifact"):
            _advance_matching_objectives(
                db,
                hunter_id,
                ObjectiveType.ACQUIRE_EQUIPMENT,
                target_key=item_name,
                increment=max(1, qty),
            )
    elif evt in (
        EventType.GUILD_CREATED,
        EventType.GUILD_INVITATION_ACCEPTED,
        EventType.GUILD_LEADERSHIP_TRANSFERRED,
    ):
        _advance_matching_objectives(
            db,
            hunter_id,
            ObjectiveType.GUILD_ACTIVITY,
            increment=1,
        )
    elif evt == EventType.GUILD_MEMBERSHIP_CHANGED:
        if str(data.get("action") or "") in ("joined", "role_changed"):
            _advance_matching_objectives(
                db,
                hunter_id,
                ObjectiveType.GUILD_ACTIVITY,
                increment=1,
            )


def register_quest_subscriber() -> None:
    event_bus.subscribe(EventType.ENEMY_DEFEATED, handle_quest_progression_event)
    event_bus.subscribe(EventType.BOSS_DEFEATED, handle_quest_progression_event)
    event_bus.subscribe(EventType.DUNGEON_RAID_COMPLETED, handle_quest_progression_event)
    event_bus.subscribe(EventType.DUNGEON_RAID_REWARDED, handle_quest_progression_event)
    event_bus.subscribe(EventType.LEVEL_UP, handle_quest_progression_event)
    event_bus.subscribe(EventType.QUEST_REWARDED, handle_quest_progression_event)
    event_bus.subscribe(EventType.ITEM_GRANTED, handle_quest_progression_event)
    event_bus.subscribe(EventType.GUILD_CREATED, handle_quest_progression_event)
    event_bus.subscribe(EventType.GUILD_INVITATION_ACCEPTED, handle_quest_progression_event)
    event_bus.subscribe(EventType.GUILD_MEMBERSHIP_CHANGED, handle_quest_progression_event)
    event_bus.subscribe(EventType.GUILD_LEADERSHIP_TRANSFERRED, handle_quest_progression_event)
