"""Repository for persistent, idempotent user notifications (Sprint 7 Module 5)."""

import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.user import Notification


class NotificationRepository:
    """Data access layer for Notification inbox, unread counts, and idempotent inserts."""

    def get_by_id_for_user(
        self, db: Session, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> Optional[Notification]:
        return (
            db.execute(
                select(Notification).where(
                    Notification.id == notification_id,
                    Notification.user_id == user_id,
                )
            )
            .scalars()
            .first()
        )

    def create_idempotent(
        self,
        db: Session,
        *,
        user_id: uuid.UUID,
        title: str,
        message: str,
        category: str = "SYSTEM",
        event_type: Optional[str] = None,
        actor_id: Optional[uuid.UUID] = None,
        payload: Optional[Dict] = None,
        source_event_id: Optional[str] = None,
    ) -> Optional[Notification]:
        """Insert a notification idempotently using a savepoint to survive PG duplicate retries."""
        clean_source = source_event_id[:128] if source_event_id else None
        if clean_source is not None:
            existing = (
                db.execute(
                    select(Notification.id).where(
                        Notification.user_id == user_id,
                        Notification.source_event_id == clean_source,
                    )
                )
                .scalars()
                .first()
            )
            if existing is not None:
                return None

        notif = Notification(
            user_id=user_id,
            title=title[:100],
            message=message[:255],
            category=category,
            event_type=event_type[:80] if event_type else None,
            actor_id=actor_id,
            payload=payload,
            source_event_id=clean_source,
            is_read=False,
            is_archived=False,
        )
        try:
            with db.begin_nested():
                db.add(notif)
                db.flush()
            return notif
        except IntegrityError:
            # Duplicate (user_id, source_event_id) under concurrent worker delivery
            return None

    def list_inbox(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        category: Optional[str] = None,
        is_read: Optional[bool] = None,
        include_archived: bool = False,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[Notification], int]:
        stmt = select(Notification).where(Notification.user_id == user_id)
        if not include_archived:
            stmt = stmt.where(Notification.is_archived.is_(False))
        if category is not None:
            stmt = stmt.where(Notification.category == category)
        if is_read is not None:
            stmt = stmt.where(Notification.is_read.is_(is_read))

        total = int(
            db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
            or 0
        )
        rows = (
            db.execute(
                stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total

    def count_unread(self, db: Session, user_id: uuid.UUID) -> int:
        return int(
            db.execute(
                select(func.count())
                .select_from(Notification)
                .where(
                    Notification.user_id == user_id,
                    Notification.is_read.is_(False),
                    Notification.is_archived.is_(False),
                )
            ).scalar_one()
            or 0
        )

    def mark_read(
        self, db: Session, notification_id: uuid.UUID, user_id: uuid.UUID, now: datetime
    ) -> Optional[Notification]:
        notif = self.get_by_id_for_user(db, notification_id, user_id)
        if notif is None:
            return None
        if not notif.is_read:
            db.execute(
                update(Notification)
                .where(
                    Notification.id == notification_id,
                    Notification.user_id == user_id,
                    Notification.is_read.is_(False),
                )
                .values(is_read=True, read_at=now)
            )
            db.refresh(notif)
        return notif

    def mark_all_read(self, db: Session, user_id: uuid.UUID, now: datetime) -> int:
        res = db.execute(
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
                Notification.is_archived.is_(False),
            )
            .values(is_read=True, read_at=now)
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def archive(
        self, db: Session, notification_id: uuid.UUID, user_id: uuid.UUID, now: datetime
    ) -> Optional[Notification]:
        notif = self.get_by_id_for_user(db, notification_id, user_id)
        if notif is None:
            return None
        if not notif.is_archived:
            notif.is_archived = True
            notif.archived_at = now
            db.flush()
        return notif

    def delete_for_user(
        self, db: Session, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> int:
        res = db.execute(
            delete(Notification).where(
                Notification.id == notification_id,
                Notification.user_id == user_id,
            )
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]
