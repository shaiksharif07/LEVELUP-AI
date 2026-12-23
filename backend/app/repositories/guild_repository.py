"""Repository for guilds, memberships, and expirable invitations (Sprint 7 Module 4)."""

import uuid
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import and_, delete, func, or_, select, update

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.social import (
    Guild,
    GuildInvitation,
    GuildInvitationStatus,
    GuildMembership,
    GuildRole,
    GuildVisibility,
)
from app.models.user import Profile, User


class GuildRepository:
    """Data access layer for guilds, memberships, and guild invitations."""

    # ---- Guilds ----

    def get_guild_by_id(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, for_update: bool = False
    ) -> Optional[Guild]:
        stmt = select(Guild).where(Guild.id == guild_id)
        if for_update:
            bind = uow.db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
        return uow.db.execute(stmt).scalars().first()

    def get_guild_by_name_or_tag(
        self, uow: AbstractUnitOfWork, name: str, tag: str
    ) -> Optional[Guild]:
        return (
            uow.db.execute(
                select(Guild).where(
                    or_(
                        func.lower(Guild.name) == name.strip().lower(),
                        func.lower(Guild.tag) == tag.strip().lower(),
                    )
                )
            )
            .scalars()
            .first()
        )

    def create_guild(self, uow: AbstractUnitOfWork, guild: Guild) -> Guild:
        uow.db.add(guild)
        return guild

    def search_public_guilds(
        self,
        uow: AbstractUnitOfWork,
        query: Optional[str],
        offset: int,
        limit: int,
    ) -> Tuple[List[Tuple[Guild, int]], int]:
        member_count_sq = (
            select(
                GuildMembership.guild_id.label("guild_id"),
                func.count(GuildMembership.id).label("member_count"),
            )
            .group_by(GuildMembership.guild_id)
            .subquery()
        )

        stmt = (
            select(
                Guild,
                func.coalesce(member_count_sq.c.member_count, 0).label("member_count"),
            )
            .outerjoin(member_count_sq, member_count_sq.c.guild_id == Guild.id)
            .where(
                Guild.is_disbanded.is_(False),
                Guild.visibility == GuildVisibility.PUBLIC,
            )
        )
        if query:
            pattern = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Guild.name).like(pattern),
                    func.lower(Guild.tag).like(pattern),
                )
            )

        total = int(
            uow.db.execute(
                select(func.count()).select_from(stmt.subquery())
            ).scalar_one()
            or 0
        )
        rows = uow.db.execute(
            stmt.order_by(Guild.created_at.desc(), Guild.name.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], int(r[1])) for r in rows], total)

    # ---- Memberships ----

    def get_membership(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        user_id: uuid.UUID,
        for_update: bool = False,
    ) -> Optional[GuildMembership]:
        stmt = select(GuildMembership).where(
            GuildMembership.guild_id == guild_id,
            GuildMembership.user_id == user_id,
        )
        if for_update:
            bind = uow.db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
        return uow.db.execute(stmt).scalars().first()

    def get_memberships_by_user(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[Tuple[GuildMembership, Guild]]:
        rows = uow.db.execute(
            select(GuildMembership, Guild)
            .join(Guild, Guild.id == GuildMembership.guild_id)
            .where(
                GuildMembership.user_id == user_id,
                Guild.is_disbanded.is_(False),
            )
            .order_by(GuildMembership.joined_at.desc())
        ).all()
        return [(r[0], r[1]) for r in rows]

    def get_leader_guilds_for_user(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[Guild]:
        stmt = (
            select(Guild)
            .where(Guild.leader_id == user_id, Guild.is_disbanded.is_(False))
            .order_by(Guild.id.asc())
        )
        bind = uow.db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return list(uow.db.execute(stmt).scalars().all())

    def count_members(self, uow: AbstractUnitOfWork, guild_id: uuid.UUID) -> int:
        return int(
            uow.db.execute(
                select(func.count())
                .select_from(GuildMembership)
                .where(GuildMembership.guild_id == guild_id)
            ).scalar_one()
            or 0
        )

    def add_member(
        self, uow: AbstractUnitOfWork, membership: GuildMembership
    ) -> GuildMembership:
        uow.db.add(membership)
        return membership

    def delete_member(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, user_id: uuid.UUID
    ) -> int:
        res = uow.db.execute(
            delete(GuildMembership).where(
                GuildMembership.guild_id == guild_id,
                GuildMembership.user_id == user_id,
            )
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def clear_all_memberships(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID
    ) -> List[uuid.UUID]:
        member_ids = list(
            uow.db.execute(
                select(GuildMembership.user_id).where(
                    GuildMembership.guild_id == guild_id
                )
            )
            .scalars()
            .all()
        )
        uow.db.execute(
            delete(GuildMembership).where(GuildMembership.guild_id == guild_id)
        )
        return member_ids

    def list_members(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[Tuple[GuildMembership, User, Optional[Profile]]], int]:
        total = self.count_members(uow, guild_id)
        rows = uow.db.execute(
            select(GuildMembership, User, Profile)
            .join(User, User.id == GuildMembership.user_id)
            .outerjoin(Profile, Profile.user_id == User.id)
            .where(GuildMembership.guild_id == guild_id)
            .order_by(GuildMembership.joined_at.asc(), User.username.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1], r[2]) for r in rows], total)

    def get_promotion_candidate(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, exclude_user_id: uuid.UUID
    ) -> Optional[GuildMembership]:
        """Prefer longest-tenured OFFICER, falling back to longest-tenured MEMBER."""
        officer = (
            uow.db.execute(
                select(GuildMembership)
                .where(
                    GuildMembership.guild_id == guild_id,
                    GuildMembership.user_id != exclude_user_id,
                    GuildMembership.role == GuildRole.OFFICER,
                )
                .order_by(GuildMembership.joined_at.asc(), GuildMembership.id.asc())
            )
            .scalars()
            .first()
        )
        if officer is not None:
            return officer
        return (
            uow.db.execute(
                select(GuildMembership)
                .where(
                    GuildMembership.guild_id == guild_id,
                    GuildMembership.user_id != exclude_user_id,
                )
                .order_by(GuildMembership.joined_at.asc(), GuildMembership.id.asc())
            )
            .scalars()
            .first()
        )

    def sync_profile_guild_name(
        self, uow: AbstractUnitOfWork, user_ids: List[uuid.UUID], guild_name: str
    ) -> None:
        if not user_ids:
            return
        uow.db.execute(
            update(Profile)
            .where(Profile.user_id.in_(user_ids))
            .values(guild=guild_name[:100])
        )

    # ---- Invitations ----

    def get_invitation(
        self,
        uow: AbstractUnitOfWork,
        invitation_id: uuid.UUID,
        for_update: bool = False,
    ) -> Optional[GuildInvitation]:
        stmt = select(GuildInvitation).where(GuildInvitation.id == invitation_id)
        if for_update:
            bind = uow.db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
        return uow.db.execute(stmt).scalars().first()

    def get_pending_invitation(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, invitee_id: uuid.UUID
    ) -> Optional[GuildInvitation]:
        return (
            uow.db.execute(
                select(GuildInvitation).where(
                    GuildInvitation.guild_id == guild_id,
                    GuildInvitation.invitee_id == invitee_id,
                    GuildInvitation.status == GuildInvitationStatus.PENDING,
                )
            )
            .scalars()
            .first()
        )

    def get_invitation_by_idempotency(
        self, uow: AbstractUnitOfWork, inviter_id: uuid.UUID, idempotency_key: str
    ) -> Optional[GuildInvitation]:
        return (
            uow.db.execute(
                select(GuildInvitation).where(
                    GuildInvitation.inviter_id == inviter_id,
                    GuildInvitation.idempotency_key == idempotency_key,
                )
            )
            .scalars()
            .first()
        )

    def save_invitation(
        self, uow: AbstractUnitOfWork, invitation: GuildInvitation
    ) -> GuildInvitation:
        uow.db.add(invitation)
        return invitation

    def claim_invitation_transition(
        self,
        uow: AbstractUnitOfWork,
        invitation_id: uuid.UUID,
        target_status: GuildInvitationStatus,
        resolved_at: datetime,
    ) -> bool:
        """Atomically transition a PENDING guild invitation via CAS UPDATE."""
        res = uow.db.execute(
            update(GuildInvitation)
            .where(
                GuildInvitation.id == invitation_id,
                GuildInvitation.status == GuildInvitationStatus.PENDING,
            )
            .values(
                status=target_status,
                resolved_at=resolved_at,
                updated_at=resolved_at,
            )
        )
        return int(res.rowcount or 0) == 1  # type: ignore[attr-defined]

    def cancel_pending_invitations_for_guild(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, now: datetime
    ) -> int:
        res = uow.db.execute(
            update(GuildInvitation)
            .where(
                GuildInvitation.guild_id == guild_id,
                GuildInvitation.status == GuildInvitationStatus.PENDING,
            )
            .values(
                status=GuildInvitationStatus.CANCELLED,
                resolved_at=now,
                updated_at=now,
            )
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def cancel_pending_invitations_between_users(
        self,
        uow: AbstractUnitOfWork,
        user_a: uuid.UUID,
        user_b: uuid.UUID,
        now: datetime,
    ) -> int:
        res = uow.db.execute(
            update(GuildInvitation)
            .where(
                GuildInvitation.status == GuildInvitationStatus.PENDING,
                or_(
                    and_(
                        GuildInvitation.inviter_id == user_a,
                        GuildInvitation.invitee_id == user_b,
                    ),
                    and_(
                        GuildInvitation.inviter_id == user_b,
                        GuildInvitation.invitee_id == user_a,
                    ),
                ),
            )
            .values(
                status=GuildInvitationStatus.CANCELLED,
                resolved_at=now,
                updated_at=now,
            )
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def list_invitations_for_user(
        self,
        uow: AbstractUnitOfWork,
        invitee_id: uuid.UUID,
        status: Optional[GuildInvitationStatus],
        offset: int,
        limit: int,
    ) -> Tuple[List[Tuple[GuildInvitation, Guild]], int]:
        stmt = (
            select(GuildInvitation, Guild)
            .join(Guild, Guild.id == GuildInvitation.guild_id)
            .where(GuildInvitation.invitee_id == invitee_id)
        )
        if status is not None:
            stmt = stmt.where(GuildInvitation.status == status)
        total = int(
            uow.db.execute(
                select(func.count()).select_from(stmt.subquery())
            ).scalar_one()
            or 0
        )
        rows = uow.db.execute(
            stmt.order_by(GuildInvitation.created_at.desc(), GuildInvitation.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1]) for r in rows], total)

    def list_invitations_for_guild(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        status: Optional[GuildInvitationStatus],
        offset: int,
        limit: int,
    ) -> Tuple[List[GuildInvitation], int]:
        stmt = select(GuildInvitation).where(GuildInvitation.guild_id == guild_id)
        if status is not None:
            stmt = stmt.where(GuildInvitation.status == status)
        total = int(
            uow.db.execute(
                select(func.count()).select_from(stmt.subquery())
            ).scalar_one()
            or 0
        )
        rows = uow.db.execute(
            stmt.order_by(GuildInvitation.created_at.desc(), GuildInvitation.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return (list(rows), total)

    def list_due_invitations(
        self, uow: AbstractUnitOfWork, now: datetime, limit: int = 100
    ) -> List[GuildInvitation]:
        return list(
            uow.db.execute(
                select(GuildInvitation)
                .where(
                    GuildInvitation.status == GuildInvitationStatus.PENDING,
                    GuildInvitation.expires_at.is_not(None),
                    GuildInvitation.expires_at <= now,
                )
                .order_by(GuildInvitation.expires_at.asc(), GuildInvitation.id.asc())
                .limit(limit)
            )
            .scalars()
            .all()
        )
