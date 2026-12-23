"""Application service for persistent, idempotent user notifications (Sprint 7 Module 5)."""

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundException
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.activity import NotificationCategory
from app.models.user import User
from app.repositories.notification_repository import NotificationRepository
from app.repositories.social_repository import SocialRepository
from app.schemas.notification import NotificationSchema


class NotificationService:
    """Manages notification inbox, unread counts, read/archive/delete, and safe delivery."""

    def __init__(
        self,
        notification_repo: NotificationRepository | None = None,
        social_repo: SocialRepository | None = None,
    ) -> None:
        self.notification_repo = notification_repo or NotificationRepository()
        self.social_repo = social_repo or SocialRepository()

    def create_notification_idempotent(
        self,
        db: Session,
        *,
        user_id: uuid.UUID,
        title: str,
        message: str,
        category: str = NotificationCategory.SYSTEM.value,
        event_type: Optional[str] = None,
        actor_id: Optional[uuid.UUID] = None,
        payload: Optional[Dict] = None,
        source_event_id: Optional[str] = None,
        respect_blocks: bool = False,
    ) -> Optional[NotificationSchema]:
        """Persist a notification if recipient is active, unblocked (optional), and not a duplicate."""
        recipient = db.get(User, user_id)
        if recipient is None or not recipient.is_active:
            return None

        if respect_blocks and actor_id is not None and actor_id != user_id:
            from app.core.unit_of_work import SQLAlchemyUnitOfWork

            if self.social_repo.is_blocked_either_way(
                SQLAlchemyUnitOfWork(db), user_id, actor_id
            ):
                return None

        created = self.notification_repo.create_idempotent(
            db,
            user_id=user_id,
            title=title,
            message=message,
            category=category,
            event_type=event_type,
            actor_id=actor_id,
            payload=payload,
            source_event_id=source_event_id,
        )
        if created is None:
            return None
        return NotificationSchema.model_validate(created)

    def list_notifications(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        *,
        category: Optional[str] = None,
        is_read: Optional[bool] = None,
        include_archived: bool = False,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[NotificationSchema], int]:
        with uow:
            rows, total = self.notification_repo.list_inbox(
                uow.db,
                user_id,
                category=category,
                is_read=is_read,
                include_archived=include_archived,
                offset=offset,
                limit=limit,
            )
            return ([NotificationSchema.model_validate(r) for r in rows], total)

    def get_unread_count(self, uow: AbstractUnitOfWork, user_id: uuid.UUID) -> int:
        with uow:
            return self.notification_repo.count_unread(uow.db, user_id)

    def mark_as_read(
        self, uow: AbstractUnitOfWork, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationSchema:
        now = datetime.now(timezone.utc)
        with uow:
            notif = self.notification_repo.mark_read(uow.db, notification_id, user_id, now)
            if notif is None:
                raise NotFoundException(
                    "Notification not found.", code="NOTIFICATION_NOT_FOUND"
                )
            return NotificationSchema.model_validate(notif)

    def mark_all_as_read(self, uow: AbstractUnitOfWork, user_id: uuid.UUID) -> int:
        now = datetime.now(timezone.utc)
        with uow:
            return self.notification_repo.mark_all_read(uow.db, user_id, now)

    def archive_notification(
        self, uow: AbstractUnitOfWork, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationSchema:
        now = datetime.now(timezone.utc)
        with uow:
            notif = self.notification_repo.archive(uow.db, notification_id, user_id, now)
            if notif is None:
                raise NotFoundException(
                    "Notification not found.", code="NOTIFICATION_NOT_FOUND"
                )
            return NotificationSchema.model_validate(notif)

    def delete_notification(
        self, uow: AbstractUnitOfWork, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> None:
        with uow:
            deleted = self.notification_repo.delete_for_user(
                uow.db, notification_id, user_id
            )
            if deleted == 0:
                raise NotFoundException(
                    "Notification not found.", code="NOTIFICATION_NOT_FOUND"
                )
