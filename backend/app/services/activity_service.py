"""Application service for privacy-aware Activity Feed (Sprint 7 Module 5)."""

import uuid
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundException
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.social import Guild, GuildMembership, GuildVisibility
from app.models.user import Profile, User, UserRole
from app.repositories.activity_repository import ActivityRepository
from app.repositories.social_repository import SocialRepository
from app.schemas.activity import ActivityEventSchema


class ActivityService:
    """Records idempotent player activity milestones and serves privacy-filtered feeds."""

    def __init__(
        self,
        activity_repo: ActivityRepository | None = None,
        social_repo: SocialRepository | None = None,
    ) -> None:
        self.activity_repo = activity_repo or ActivityRepository()
        self.social_repo = social_repo or SocialRepository()

    def record_activity_idempotent(
        self,
        db: Session,
        *,
        actor_id: Optional[uuid.UUID],
        guild_id: Optional[uuid.UUID] = None,
        category: str,
        event_type: str,
        summary: str,
        payload: Optional[Dict] = None,
        source_event_id: Optional[str] = None,
        visibility: Optional[str] = None,
    ) -> Optional[ActivityEventSchema]:
        resolved_vis = visibility or "PUBLIC"
        if visibility is None and actor_id is not None:
            prof = db.get(Profile, actor_id)
            if prof is not None and prof.profile_visibility in (
                "PUBLIC",
                "FRIENDS_ONLY",
                "PRIVATE",
            ):
                resolved_vis = prof.profile_visibility

        created = self.activity_repo.create_idempotent(
            db,
            actor_id=actor_id,
            guild_id=guild_id,
            category=category,
            event_type=event_type,
            visibility=resolved_vis,
            summary=summary,
            payload=payload,
            source_event_id=source_event_id,
        )
        if created is None:
            return None
        return ActivityEventSchema(
            id=created.id,
            actor_id=created.actor_id,
            guild_id=created.guild_id,
            category=created.category,
            event_type=created.event_type,
            visibility=created.visibility,
            summary=created.summary,
            payload=created.payload,
            created_at=created.created_at,
        )

    def list_feed(
        self,
        uow: AbstractUnitOfWork,
        viewer: User,
        *,
        category: Optional[str] = None,
        guild_id: Optional[uuid.UUID] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[ActivityEventSchema], int]:
        with uow:
            rows, total = self.activity_repo.list_feed(
                uow.db,
                viewer_id=viewer.id,
                is_admin=viewer.role == UserRole.ADMIN,
                category=category,
                guild_id=guild_id,
                offset=offset,
                limit=limit,
            )
            return (
                [
                    ActivityEventSchema(
                        id=ev.id,
                        actor_id=ev.actor_id,
                        actor_username=user.username if user else None,
                        guild_id=ev.guild_id,
                        category=ev.category,
                        event_type=ev.event_type,
                        visibility=ev.visibility,
                        summary=ev.summary,
                        payload=ev.payload,
                        created_at=ev.created_at,
                    )
                    for ev, user in rows
                ],
                total,
            )

    def list_player_activity(
        self,
        uow: AbstractUnitOfWork,
        viewer: User,
        target_user_id: uuid.UUID,
        *,
        category: Optional[str] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[ActivityEventSchema], int]:
        with uow:
            target = uow.db.get(User, target_user_id)
            if target is None or not target.is_active:
                raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")
            if (
                viewer.id != target_user_id
                and viewer.role != UserRole.ADMIN
                and self.social_repo.is_blocked_either_way(uow, viewer.id, target_user_id)
            ):
                raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")

            rows, total = self.activity_repo.list_feed(
                uow.db,
                viewer_id=viewer.id,
                is_admin=viewer.role == UserRole.ADMIN,
                category=category,
                actor_id=target_user_id,
                offset=offset,
                limit=limit,
            )
            return (
                [
                    ActivityEventSchema(
                        id=ev.id,
                        actor_id=ev.actor_id,
                        actor_username=user.username if user else None,
                        guild_id=ev.guild_id,
                        category=ev.category,
                        event_type=ev.event_type,
                        visibility=ev.visibility,
                        summary=ev.summary,
                        payload=ev.payload,
                        created_at=ev.created_at,
                    )
                    for ev, user in rows
                ],
                total,
            )

    def list_guild_activity(
        self,
        uow: AbstractUnitOfWork,
        viewer: User,
        guild_id: uuid.UUID,
        *,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[ActivityEventSchema], int]:
        with uow:
            guild = uow.db.get(Guild, guild_id)
            if guild is None:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            if guild.visibility == GuildVisibility.PRIVATE and viewer.role != UserRole.ADMIN:
                mem = (
                    uow.db.query(GuildMembership)
                    .filter(
                        GuildMembership.guild_id == guild_id,
                        GuildMembership.user_id == viewer.id,
                    )
                    .first()
                )
                if mem is None:
                    raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")

            rows, total = self.activity_repo.list_feed(
                uow.db,
                viewer_id=viewer.id,
                is_admin=viewer.role == UserRole.ADMIN,
                guild_id=guild_id,
                offset=offset,
                limit=limit,
            )
            return (
                [
                    ActivityEventSchema(
                        id=ev.id,
                        actor_id=ev.actor_id,
                        actor_username=user.username if user else None,
                        guild_id=ev.guild_id,
                        category=ev.category,
                        event_type=ev.event_type,
                        visibility=ev.visibility,
                        summary=ev.summary,
                        payload=ev.payload,
                        created_at=ev.created_at,
                    )
                    for ev, user in rows
                ],
                total,
            )
