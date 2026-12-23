"""Repository for privacy-aware paginated Activity Feed queries (Sprint 7 Module 5)."""

import uuid
from typing import Dict, List, Optional, Tuple

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.activity import ActivityEvent
from app.models.social import Friendship, GuildMembership, PlayerBlock
from app.models.user import Profile, User


class ActivityRepository:
    """Data access layer for idempotent ActivityEvent records and filtered feed reads."""

    def create_idempotent(
        self,
        db: Session,
        *,
        actor_id: Optional[uuid.UUID],
        guild_id: Optional[uuid.UUID],
        category: str,
        event_type: str,
        visibility: str,
        summary: str,
        payload: Optional[Dict] = None,
        source_event_id: Optional[str] = None,
    ) -> Optional[ActivityEvent]:
        """Insert an activity record idempotently using a savepoint for safe retries."""
        clean_source = source_event_id[:128] if source_event_id else None
        if clean_source is not None:
            existing = (
                db.execute(
                    select(ActivityEvent.id).where(
                        ActivityEvent.event_type == event_type,
                        ActivityEvent.source_event_id == clean_source,
                    )
                )
                .scalars()
                .first()
            )
            if existing is not None:
                return None

        item = ActivityEvent(
            actor_id=actor_id,
            guild_id=guild_id,
            category=category,
            event_type=event_type[:80],
            visibility=visibility,
            summary=summary[:255],
            payload=payload,
            source_event_id=clean_source,
        )
        try:
            with db.begin_nested():
                db.add(item)
                db.flush()
            return item
        except IntegrityError:
            return None

    def _friend_ids_subquery(self, viewer_id: uuid.UUID):
        return select(
            func.coalesce(
                select(Friendship.user_high_id)
                .where(Friendship.user_low_id == viewer_id)
                .limit(0)
                .scalar_subquery(),
                viewer_id,
            )
        )

    def get_friend_ids(self, db: Session, viewer_id: uuid.UUID) -> List[uuid.UUID]:
        rows = db.execute(
            select(Friendship.user_low_id, Friendship.user_high_id).where(
                or_(
                    Friendship.user_low_id == viewer_id,
                    Friendship.user_high_id == viewer_id,
                )
            )
        ).all()
        return [high if low == viewer_id else low for low, high in rows]

    def get_guild_ids(self, db: Session, viewer_id: uuid.UUID) -> List[uuid.UUID]:
        return list(
            db.execute(
                select(GuildMembership.guild_id).where(
                    GuildMembership.user_id == viewer_id
                )
            )
            .scalars()
            .all()
        )

    def list_feed(
        self,
        db: Session,
        viewer_id: uuid.UUID,
        *,
        is_admin: bool = False,
        category: Optional[str] = None,
        guild_id: Optional[uuid.UUID] = None,
        actor_id: Optional[uuid.UUID] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Tuple[List[Tuple[ActivityEvent, Optional[User]]], int]:
        """Single-join feed query enforcing active users, blocks, and current profile visibility."""
        stmt = (
            select(ActivityEvent, User)
            .outerjoin(User, User.id == ActivityEvent.actor_id)
            .outerjoin(Profile, Profile.user_id == ActivityEvent.actor_id)
        )

        # Exclude deleted/inactive actors (except guild-level events where actor_id is NULL)
        stmt = stmt.where(
            or_(
                ActivityEvent.actor_id.is_(None),
                User.is_active.is_(True),
            )
        )

        if category is not None:
            stmt = stmt.where(ActivityEvent.category == category)
        if guild_id is not None:
            stmt = stmt.where(ActivityEvent.guild_id == guild_id)
        if actor_id is not None:
            stmt = stmt.where(ActivityEvent.actor_id == actor_id)

        if not is_admin:
            blocked_by_me = select(PlayerBlock.blocked_id).where(
                PlayerBlock.blocker_id == viewer_id
            )
            blocking_me = select(PlayerBlock.blocker_id).where(
                PlayerBlock.blocked_id == viewer_id
            )
            stmt = stmt.where(
                or_(
                    ActivityEvent.actor_id.is_(None),
                    and_(
                        ActivityEvent.actor_id.not_in(blocked_by_me),
                        ActivityEvent.actor_id.not_in(blocking_me),
                    ),
                )
            )

            friend_ids = self.get_friend_ids(db, viewer_id)
            my_guild_ids = self.get_guild_ids(db, viewer_id)

            public_clause = and_(
                ActivityEvent.visibility == "PUBLIC",
                or_(
                    Profile.profile_visibility.is_(None),
                    Profile.profile_visibility == "PUBLIC",
                ),
            )
            friend_clause = (
                and_(
                    ActivityEvent.actor_id.in_(friend_ids),
                    ActivityEvent.visibility.in_(("PUBLIC", "FRIENDS_ONLY")),
                    or_(
                        Profile.profile_visibility.is_(None),
                        Profile.profile_visibility.in_(("PUBLIC", "FRIENDS_ONLY")),
                    ),
                )
                if friend_ids
                else None
            )
            guild_clause = (
                and_(
                    ActivityEvent.guild_id.in_(my_guild_ids),
                    ActivityEvent.visibility == "PUBLIC",
                )
                if my_guild_ids
                else None
            )

            visibility_clauses = [
                ActivityEvent.actor_id == viewer_id,
                public_clause,
            ]
            if friend_clause is not None:
                visibility_clauses.append(friend_clause)
            if guild_clause is not None:
                visibility_clauses.append(guild_clause)

            stmt = stmt.where(or_(*visibility_clauses))

        total = int(
            db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
            or 0
        )
        rows = db.execute(
            stmt.order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1]) for r in rows], total)
