"""Domain service for Guilds, Memberships, Roles, and Invitations (Sprint 7 Module 4)."""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.social import (
    Guild,
    GuildInvitation,
    GuildInvitationStatus,
    GuildMembership,
    GuildRole,
    GuildVisibility,
)
from app.models.user import User
from app.repositories.guild_repository import GuildRepository
from app.repositories.social_repository import SocialRepository
from app.schemas.guild import (
    GuildInvitationSchema,
    GuildMemberSchema,
    GuildSchema,
)

logger = logging.getLogger(__name__)


def _to_guild_schema(guild: Guild, member_count: int) -> GuildSchema:
    return GuildSchema(
        id=guild.id,
        name=guild.name,
        tag=guild.tag,
        description=guild.description,
        visibility=guild.visibility,
        leader_id=guild.leader_id,
        max_members=guild.max_members,
        member_count=member_count,
        is_disbanded=guild.is_disbanded,
        disbanded_at=guild.disbanded_at,
        created_at=guild.created_at,
        updated_at=guild.updated_at,
    )


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class GuildService:
    """Transactional guild lifecycle, capacity, role authorization, and invitation service."""

    def __init__(
        self,
        guild_repo: GuildRepository | None = None,
        social_repo: SocialRepository | None = None,
    ) -> None:
        self.guild_repo = guild_repo or GuildRepository()
        self.social_repo = social_repo or SocialRepository()

    def _is_invitation_expired(self, inv: GuildInvitation, now: datetime) -> bool:
        expires = _ensure_utc(inv.expires_at)
        return expires is not None and expires <= now

    def create_guild(
        self,
        uow: AbstractUnitOfWork,
        leader_id: uuid.UUID,
        name: str,
        tag: str,
        description: Optional[str] = None,
        visibility: GuildVisibility = GuildVisibility.PUBLIC,
        max_members: Optional[int] = None,
    ) -> GuildSchema:
        clean_name = name.strip()
        clean_tag = tag.strip().upper()
        cap = (
            max_members
            if max_members is not None
            else settings.GUILD_MAX_MEMBERS_DEFAULT
        )
        if cap < 2 or cap > settings.GUILD_MAX_MEMBERS_LIMIT:
            raise ValidationException(
                f"Guild capacity must be between 2 and {settings.GUILD_MAX_MEMBERS_LIMIT}.",
                code="INVALID_GUILD_CAPACITY",
            )

        with uow:
            existing = self.guild_repo.get_guild_by_name_or_tag(
                uow, clean_name, clean_tag
            )
            if existing is not None:
                raise ConflictException(
                    "A guild with this name or tag already exists.",
                    code="GUILD_ALREADY_EXISTS",
                )

            guild = Guild(
                name=clean_name,
                tag=clean_tag,
                description=description.strip() if description else None,
                visibility=visibility,
                leader_id=leader_id,
                max_members=cap,
            )
            self.guild_repo.create_guild(uow, guild)
            try:
                uow.flush()
            except IntegrityError:
                raise ConflictException(
                    "A guild with this name or tag already exists.",
                    code="GUILD_ALREADY_EXISTS",
                )

            self.guild_repo.add_member(
                uow,
                GuildMembership(
                    guild_id=guild.id,
                    user_id=leader_id,
                    role=GuildRole.LEADER,
                ),
            )
            self.guild_repo.sync_profile_guild_name(uow, [leader_id], guild.name)
            uow.flush()

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_CREATED,
                    user_id=leader_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "name": guild.name,
                        "tag": guild.tag,
                        "visibility": guild.visibility.value,
                    },
                )
            )
            return _to_guild_schema(guild, member_count=1)

    def get_guild(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, viewer_id: Optional[uuid.UUID] = None
    ) -> GuildSchema:
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            if guild.visibility == GuildVisibility.PRIVATE:
                if viewer_id is None:
                    raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
                membership = self.guild_repo.get_membership(uow, guild.id, viewer_id)
                if membership is None:
                    raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            count = self.guild_repo.count_members(uow, guild.id)
            return _to_guild_schema(guild, count)

    def search_public_guilds(
        self,
        uow: AbstractUnitOfWork,
        query: Optional[str],
        offset: int,
        limit: int,
    ) -> Tuple[List[GuildSchema], int]:
        with uow:
            rows, total = self.guild_repo.search_public_guilds(
                uow, query=query, offset=offset, limit=limit
            )
            return ([_to_guild_schema(g, c) for g, c in rows], total)

    def list_my_guilds(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[GuildSchema]:
        with uow:
            memberships = self.guild_repo.get_memberships_by_user(uow, user_id)
            return [
                _to_guild_schema(g, self.guild_repo.count_members(uow, g.id))
                for _, g in memberships
            ]

    def list_members(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        viewer_id: Optional[uuid.UUID],
        offset: int,
        limit: int,
    ) -> Tuple[List[GuildMemberSchema], int]:
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            if guild.visibility == GuildVisibility.PRIVATE:
                if viewer_id is None or self.guild_repo.get_membership(uow, guild.id, viewer_id) is None:
                    raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            rows, total = self.guild_repo.list_members(uow, guild_id, offset, limit)
            return (
                [
                    GuildMemberSchema(
                        id=m.id,
                        guild_id=m.guild_id,
                        user_id=m.user_id,
                        username=u.username,
                        role=m.role,
                        level=p.level if p else None,
                        rank=p.rank if p else None,
                        joined_at=m.joined_at,
                    )
                    for m, u, p in rows
                ],
                total,
            )

    def update_guild(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        actor_id: uuid.UUID,
        description: Optional[str] = None,
        visibility: Optional[GuildVisibility] = None,
        max_members: Optional[int] = None,
    ) -> GuildSchema:
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            actor_mem = self.guild_repo.get_membership(uow, guild_id, actor_id)
            if actor_mem is None or actor_mem.role not in (GuildRole.LEADER, GuildRole.OFFICER):
                raise ForbiddenException(
                    "Only guild leaders or officers can update guild settings.",
                    code="GUILD_PERMISSION_DENIED",
                )
            current_count = self.guild_repo.count_members(uow, guild_id)
            if max_members is not None:
                if max_members < current_count:
                    raise ValidationException(
                        f"Cannot reduce guild capacity below current member count ({current_count}).",
                        code="CAPACITY_BELOW_MEMBERS",
                    )
                if max_members < 2 or max_members > settings.GUILD_MAX_MEMBERS_LIMIT:
                    raise ValidationException(
                        f"Guild capacity must be between 2 and {settings.GUILD_MAX_MEMBERS_LIMIT}.",
                        code="INVALID_GUILD_CAPACITY",
                    )
                guild.max_members = max_members
            if description is not None:
                guild.description = description.strip() or None
            if visibility is not None:
                if actor_mem.role != GuildRole.LEADER:
                    raise ForbiddenException(
                        "Only the guild leader can change guild visibility.",
                        code="GUILD_LEADER_REQUIRED",
                    )
                guild.visibility = visibility
            uow.flush()

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_UPDATED,
                    user_id=actor_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "visibility": guild.visibility.value,
                        "max_members": guild.max_members,
                    },
                )
            )
            return _to_guild_schema(guild, current_count)

    # ---- Membership Actions ----

    def join_public_guild(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, user_id: uuid.UUID
    ) -> GuildSchema:
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            if guild.visibility != GuildVisibility.PUBLIC:
                raise ForbiddenException(
                    "This guild requires an invitation to join.",
                    code="GUILD_INVITE_REQUIRED",
                )
            if guild.leader_id and self.social_repo.is_blocked_either_way(
                uow, user_id, guild.leader_id
            ):
                raise ForbiddenException(
                    "Unable to join this guild.", code="GUILD_JOIN_RESTRICTED"
                )
            if self.guild_repo.get_membership(uow, guild_id, user_id) is not None:
                raise ConflictException(
                    "You are already a member of this guild.",
                    code="ALREADY_GUILD_MEMBER",
                )
            count = self.guild_repo.count_members(uow, guild_id)
            if count >= guild.max_members:
                raise ConflictException(
                    "This guild has reached maximum member capacity.",
                    code="GUILD_FULL",
                )

            self.guild_repo.add_member(
                uow,
                GuildMembership(
                    guild_id=guild_id, user_id=user_id, role=GuildRole.MEMBER
                ),
            )
            try:
                uow.flush()
            except IntegrityError:
                raise ConflictException(
                    "You are already a member of this guild.",
                    code="ALREADY_GUILD_MEMBER",
                )

            self.guild_repo.sync_profile_guild_name(uow, [user_id], guild.name)
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_MEMBERSHIP_CHANGED,
                    user_id=user_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "member_id": str(user_id),
                        "action": "joined",
                        "role": GuildRole.MEMBER.value,
                    },
                )
            )
            return _to_guild_schema(guild, count + 1)

    def leave_guild(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, user_id: uuid.UUID
    ) -> None:
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            mem = self.guild_repo.get_membership(uow, guild_id, user_id)
            if mem is None:
                raise NotFoundException(
                    "You are not a member of this guild.",
                    code="GUILD_MEMBERSHIP_NOT_FOUND",
                )
            if mem.role == GuildRole.LEADER:
                raise ConflictException(
                    "Guild leader must transfer leadership or disband the guild before leaving.",
                    code="LEADER_CANNOT_LEAVE",
                )

            self.guild_repo.delete_member(uow, guild_id, user_id)
            self.guild_repo.sync_profile_guild_name(uow, [user_id], "None")
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_MEMBERSHIP_CHANGED,
                    user_id=user_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "member_id": str(user_id),
                        "action": "left",
                    },
                )
            )

    def kick_member(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        actor_id: uuid.UUID,
        target_user_id: uuid.UUID,
    ) -> None:
        if actor_id == target_user_id:
            raise ValidationException(
                "Use the leave endpoint to exit the guild.",
                code="CANNOT_KICK_SELF",
            )
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            actor_mem = self.guild_repo.get_membership(uow, guild_id, actor_id)
            if actor_mem is None or actor_mem.role not in (GuildRole.LEADER, GuildRole.OFFICER):
                raise ForbiddenException(
                    "Insufficient guild permissions to kick members.",
                    code="GUILD_PERMISSION_DENIED",
                )
            target_mem = self.guild_repo.get_membership(uow, guild_id, target_user_id)
            if target_mem is None:
                raise NotFoundException(
                    "Target player is not a member of this guild.",
                    code="GUILD_MEMBERSHIP_NOT_FOUND",
                )
            if target_mem.role == GuildRole.LEADER:
                raise ForbiddenException(
                    "The guild leader cannot be kicked.", code="CANNOT_KICK_LEADER"
                )
            if actor_mem.role == GuildRole.OFFICER and target_mem.role != GuildRole.MEMBER:
                raise ForbiddenException(
                    "Officers can only kick regular members.",
                    code="GUILD_PERMISSION_DENIED",
                )

            self.guild_repo.delete_member(uow, guild_id, target_user_id)
            self.guild_repo.sync_profile_guild_name(uow, [target_user_id], "None")
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_MEMBERSHIP_CHANGED,
                    user_id=actor_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "member_id": str(target_user_id),
                        "action": "kicked",
                    },
                )
            )

    def assign_role(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        actor_id: uuid.UUID,
        target_user_id: uuid.UUID,
        new_role: GuildRole,
    ) -> GuildMemberSchema:
        if new_role == GuildRole.LEADER:
            raise ValidationException(
                "Use the transfer-leadership endpoint to change guild leader.",
                code="USE_TRANSFER_LEADERSHIP",
            )
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            actor_mem = self.guild_repo.get_membership(uow, guild_id, actor_id)
            if actor_mem is None or actor_mem.role != GuildRole.LEADER:
                raise ForbiddenException(
                    "Only the guild leader can assign roles.",
                    code="GUILD_LEADER_REQUIRED",
                )
            target_mem = self.guild_repo.get_membership(
                uow, guild_id, target_user_id, for_update=True
            )
            if target_mem is None:
                raise NotFoundException(
                    "Target player is not a member of this guild.",
                    code="GUILD_MEMBERSHIP_NOT_FOUND",
                )
            if target_mem.role == GuildRole.LEADER:
                raise ConflictException(
                    "Cannot demote the guild leader via role assignment.",
                    code="LEADER_ROLE_LOCKED",
                )

            old_role = target_mem.role
            target_mem.role = new_role
            uow.flush()

            user = uow.db.get(User, target_user_id)
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_MEMBERSHIP_CHANGED,
                    user_id=actor_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "member_id": str(target_user_id),
                        "action": "role_changed",
                        "old_role": old_role.value,
                        "new_role": new_role.value,
                    },
                )
            )
            return GuildMemberSchema(
                id=target_mem.id,
                guild_id=target_mem.guild_id,
                user_id=target_mem.user_id,
                username=user.username if user else "",
                role=target_mem.role,
                joined_at=target_mem.joined_at,
            )

    def transfer_leadership(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        current_leader_id: uuid.UUID,
        new_leader_id: uuid.UUID,
    ) -> GuildSchema:
        if current_leader_id == new_leader_id:
            raise ValidationException(
                "You are already the guild leader.",
                code="ALREADY_GUILD_LEADER",
            )
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            old_leader_mem = self.guild_repo.get_membership(
                uow, guild_id, current_leader_id, for_update=True
            )
            if old_leader_mem is None or old_leader_mem.role != GuildRole.LEADER:
                raise ForbiddenException(
                    "Only the current guild leader can transfer leadership.",
                    code="GUILD_LEADER_REQUIRED",
                )
            new_leader_mem = self.guild_repo.get_membership(
                uow, guild_id, new_leader_id, for_update=True
            )
            if new_leader_mem is None:
                raise NotFoundException(
                    "Target player is not a member of this guild.",
                    code="GUILD_MEMBERSHIP_NOT_FOUND",
                )

            # Demote current leader and FLUSH first so partial unique index uq_guild_single_leader stays valid
            old_leader_mem.role = GuildRole.OFFICER
            uow.flush()
            new_leader_mem.role = GuildRole.LEADER
            guild.leader_id = new_leader_id
            uow.flush()

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_LEADERSHIP_TRANSFERRED,
                    user_id=current_leader_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "old_leader_id": str(current_leader_id),
                        "new_leader_id": str(new_leader_id),
                    },
                )
            )
            return _to_guild_schema(guild, self.guild_repo.count_members(uow, guild_id))

    def disband_guild(
        self, uow: AbstractUnitOfWork, guild_id: uuid.UUID, actor_id: uuid.UUID
    ) -> GuildSchema:
        now = datetime.now(timezone.utc)
        with uow:
            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            actor_mem = self.guild_repo.get_membership(uow, guild_id, actor_id)
            if actor_mem is None or actor_mem.role != GuildRole.LEADER:
                raise ForbiddenException(
                    "Only the guild leader can disband the guild.",
                    code="GUILD_LEADER_REQUIRED",
                )

            self.guild_repo.cancel_pending_invitations_for_guild(uow, guild_id, now)
            member_ids = self.guild_repo.clear_all_memberships(uow, guild_id)
            self.guild_repo.sync_profile_guild_name(uow, member_ids, "None")

            guild.is_disbanded = True
            guild.disbanded_at = now
            guild.leader_id = None
            uow.flush()

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_DISBANDED,
                    user_id=actor_id,
                    source="GuildService",
                    data={
                        "guild_id": str(guild.id),
                        "guild_name": guild.name,
                        "members_released": len(member_ids),
                        "member_ids": [str(mid) for mid in member_ids],
                    },
                )
            )
            return _to_guild_schema(guild, member_count=0)

    # ---- Invitations ----

    def invite_player(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        inviter_id: uuid.UUID,
        invitee_id: uuid.UUID,
        message: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        expires_in_hours: Optional[int] = None,
    ) -> GuildInvitationSchema:
        if inviter_id == invitee_id:
            raise ValidationException(
                "You cannot invite yourself to a guild.",
                code="SELF_GUILD_INVITE",
            )
        now = datetime.now(timezone.utc)
        hours = (
            expires_in_hours
            if expires_in_hours is not None
            else max(1, settings.GUILD_INVITATION_EXPIRATION_HOURS)
        )
        expires_at = now + timedelta(hours=hours)

        with uow:
            if idempotency_key:
                existing_idem = self.guild_repo.get_invitation_by_idempotency(
                    uow, inviter_id, idempotency_key
                )
                if existing_idem is not None:
                    if (
                        existing_idem.guild_id != guild_id
                        or existing_idem.invitee_id != invitee_id
                    ):
                        raise ConflictException(
                            "Idempotency key already used for a different invitation.",
                            code="IDEMPOTENCY_KEY_CONFLICT",
                        )
                    return GuildInvitationSchema.model_validate(existing_idem)

            guild = self.guild_repo.get_guild_by_id(uow, guild_id, for_update=True)
            if guild is None or guild.is_disbanded:
                raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
            inviter_mem = self.guild_repo.get_membership(uow, guild_id, inviter_id)
            if inviter_mem is None or inviter_mem.role not in (
                GuildRole.LEADER,
                GuildRole.OFFICER,
            ):
                raise ForbiddenException(
                    "Only guild leaders or officers can send invitations.",
                    code="GUILD_PERMISSION_DENIED",
                )
            invitee = uow.db.get(User, invitee_id)
            if invitee is None or not invitee.is_active:
                raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")

            if self.social_repo.is_blocked_either_way(uow, inviter_id, invitee_id) or (
                guild.leader_id is not None
                and self.social_repo.is_blocked_either_way(uow, guild.leader_id, invitee_id)
            ):
                raise ForbiddenException(
                    "Unable to send guild invitation to this player.",
                    code="GUILD_INVITE_RESTRICTED",
                )

            if self.guild_repo.get_membership(uow, guild_id, invitee_id) is not None:
                raise ConflictException(
                    "Player is already a member of this guild.",
                    code="ALREADY_GUILD_MEMBER",
                )

            if self.guild_repo.get_pending_invitation(uow, guild_id, invitee_id) is not None:
                raise ConflictException(
                    "A pending invitation already exists for this player.",
                    code="GUILD_INVITE_EXISTS",
                )

            inv = GuildInvitation(
                guild_id=guild_id,
                inviter_id=inviter_id,
                invitee_id=invitee_id,
                status=GuildInvitationStatus.PENDING,
                message=message.strip() if message else None,
                idempotency_key=idempotency_key,
                expires_at=expires_at,
            )
            self.guild_repo.save_invitation(uow, inv)
            try:
                uow.flush()
            except IntegrityError:
                raise ConflictException(
                    "Duplicate or conflicting guild invitation.",
                    code="GUILD_INVITE_EXISTS",
                )

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_INVITATION_CREATED,
                    user_id=inviter_id,
                    source="GuildService",
                    data={
                        "invitation_id": str(inv.id),
                        "guild_id": str(guild.id),
                        "invitee_id": str(invitee_id),
                        "expires_at": expires_at.isoformat(),
                    },
                )
            )
            return GuildInvitationSchema(
                id=inv.id,
                guild_id=inv.guild_id,
                guild_name=guild.name,
                inviter_id=inv.inviter_id,
                invitee_id=inv.invitee_id,
                status=inv.status,
                message=inv.message,
                expires_at=inv.expires_at,
                resolved_at=inv.resolved_at,
                created_at=inv.created_at,
            )

    def accept_invitation(
        self,
        uow: AbstractUnitOfWork,
        invitation_id: uuid.UUID,
        actor_id: uuid.UUID,
        now: Optional[datetime] = None,
    ) -> GuildInvitationSchema:
        current_time = now or datetime.now(timezone.utc)
        expired = False
        with uow:
            inv = self.guild_repo.get_invitation(uow, invitation_id, for_update=True)
            if inv is None:
                raise NotFoundException(
                    "Guild invitation not found.", code="GUILD_INVITE_NOT_FOUND"
                )
            if inv.invitee_id != actor_id:
                raise ForbiddenException(
                    "Only the invited player can accept this invitation.",
                    code="GUILD_INVITE_FORBIDDEN",
                )
            if inv.status != GuildInvitationStatus.PENDING:
                raise ConflictException(
                    f"Invitation is already {inv.status.value}.",
                    code="GUILD_INVITE_RESOLVED",
                )
            if self._is_invitation_expired(inv, current_time):
                if self.guild_repo.claim_invitation_transition(
                    uow, inv.id, GuildInvitationStatus.EXPIRED, current_time
                ):
                    uow.collect_event(
                        DomainEvent(
                            event_type=EventType.GUILD_INVITATION_EXPIRED,
                            user_id=actor_id,
                            source="GuildService",
                            data={"invitation_id": str(inv.id), "guild_id": str(inv.guild_id)},
                        )
                    )
                uow.commit()
                expired = True
            else:
                guild = self.guild_repo.get_guild_by_id(uow, inv.guild_id, for_update=True)
                if guild is None or guild.is_disbanded:
                    raise NotFoundException("Guild not found.", code="GUILD_NOT_FOUND")
                if (
                    inv.inviter_id is not None
                    and self.social_repo.is_blocked_either_way(uow, actor_id, inv.inviter_id)
                ) or (
                    guild.leader_id is not None
                    and self.social_repo.is_blocked_either_way(uow, actor_id, guild.leader_id)
                ):
                    raise ForbiddenException(
                        "Unable to accept this guild invitation.",
                        code="GUILD_INVITE_RESTRICTED",
                    )
                if self.guild_repo.get_membership(uow, guild.id, actor_id) is not None:
                    raise ConflictException(
                        "You are already a member of this guild.",
                        code="ALREADY_GUILD_MEMBER",
                    )
                if self.guild_repo.count_members(uow, guild.id) >= guild.max_members:
                    raise ConflictException(
                        "This guild has reached maximum member capacity.",
                        code="GUILD_FULL",
                    )

                if not self.guild_repo.claim_invitation_transition(
                    uow, inv.id, GuildInvitationStatus.ACCEPTED, current_time
                ):
                    raise ConflictException(
                        "Invitation has already been resolved.",
                        code="GUILD_INVITE_RESOLVED",
                    )

                self.guild_repo.add_member(
                    uow,
                    GuildMembership(
                        guild_id=guild.id,
                        user_id=actor_id,
                        role=GuildRole.MEMBER,
                    ),
                )
                try:
                    uow.flush()
                except IntegrityError:
                    raise ConflictException(
                        "You are already a member of this guild.",
                        code="ALREADY_GUILD_MEMBER",
                    )

                self.guild_repo.sync_profile_guild_name(uow, [actor_id], guild.name)
                inv.status = GuildInvitationStatus.ACCEPTED
                inv.resolved_at = current_time
                uow.collect_event(
                    DomainEvent(
                        event_type=EventType.GUILD_INVITATION_ACCEPTED,
                        user_id=actor_id,
                        source="GuildService",
                        data={
                            "invitation_id": str(inv.id),
                            "guild_id": str(guild.id),
                            "invitee_id": str(actor_id),
                        },
                    )
                )
                return GuildInvitationSchema(
                    id=inv.id,
                    guild_id=inv.guild_id,
                    guild_name=guild.name,
                    inviter_id=inv.inviter_id,
                    invitee_id=inv.invitee_id,
                    status=inv.status,
                    message=inv.message,
                    expires_at=inv.expires_at,
                    resolved_at=inv.resolved_at,
                    created_at=inv.created_at,
                )

        if expired:
            raise ConflictException(
                "This guild invitation has expired.", code="GUILD_INVITE_EXPIRED"
            )
        raise ConflictException("Invitation could not be accepted.", code="GUILD_INVITE_RESOLVED")

    def reject_invitation(
        self, uow: AbstractUnitOfWork, invitation_id: uuid.UUID, actor_id: uuid.UUID
    ) -> GuildInvitationSchema:
        now = datetime.now(timezone.utc)
        with uow:
            inv = self.guild_repo.get_invitation(uow, invitation_id, for_update=True)
            if inv is None:
                raise NotFoundException(
                    "Guild invitation not found.", code="GUILD_INVITE_NOT_FOUND"
                )
            if inv.invitee_id != actor_id:
                raise ForbiddenException(
                    "Only the invited player can reject this invitation.",
                    code="GUILD_INVITE_FORBIDDEN",
                )
            if not self.guild_repo.claim_invitation_transition(
                uow, inv.id, GuildInvitationStatus.REJECTED, now
            ):
                raise ConflictException(
                    f"Invitation is already {inv.status.value}.",
                    code="GUILD_INVITE_RESOLVED",
                )
            inv.status = GuildInvitationStatus.REJECTED
            inv.resolved_at = now
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_INVITATION_REJECTED,
                    user_id=actor_id,
                    source="GuildService",
                    data={"invitation_id": str(inv.id), "guild_id": str(inv.guild_id)},
                )
            )
            return GuildInvitationSchema.model_validate(inv)

    def cancel_invitation(
        self, uow: AbstractUnitOfWork, invitation_id: uuid.UUID, actor_id: uuid.UUID
    ) -> GuildInvitationSchema:
        now = datetime.now(timezone.utc)
        with uow:
            inv = self.guild_repo.get_invitation(uow, invitation_id, for_update=True)
            if inv is None:
                raise NotFoundException(
                    "Guild invitation not found.", code="GUILD_INVITE_NOT_FOUND"
                )
            actor_mem = self.guild_repo.get_membership(uow, inv.guild_id, actor_id)
            if inv.inviter_id != actor_id and (
                actor_mem is None or actor_mem.role != GuildRole.LEADER
            ):
                raise ForbiddenException(
                    "Only the inviter or guild leader can cancel this invitation.",
                    code="GUILD_INVITE_FORBIDDEN",
                )
            if not self.guild_repo.claim_invitation_transition(
                uow, inv.id, GuildInvitationStatus.CANCELLED, now
            ):
                raise ConflictException(
                    f"Invitation is already {inv.status.value}.",
                    code="GUILD_INVITE_RESOLVED",
                )
            inv.status = GuildInvitationStatus.CANCELLED
            inv.resolved_at = now
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.GUILD_INVITATION_CANCELLED,
                    user_id=actor_id,
                    source="GuildService",
                    data={"invitation_id": str(inv.id), "guild_id": str(inv.guild_id)},
                )
            )
            return GuildInvitationSchema.model_validate(inv)

    def list_my_invitations(
        self,
        uow: AbstractUnitOfWork,
        invitee_id: uuid.UUID,
        status: Optional[GuildInvitationStatus],
        offset: int,
        limit: int,
    ) -> Tuple[List[GuildInvitationSchema], int]:
        with uow:
            rows, total = self.guild_repo.list_invitations_for_user(
                uow, invitee_id, status, offset, limit
            )
            return (
                [
                    GuildInvitationSchema(
                        id=inv.id,
                        guild_id=inv.guild_id,
                        guild_name=guild.name,
                        inviter_id=inv.inviter_id,
                        invitee_id=inv.invitee_id,
                        status=inv.status,
                        message=inv.message,
                        expires_at=inv.expires_at,
                        resolved_at=inv.resolved_at,
                        created_at=inv.created_at,
                    )
                    for inv, guild in rows
                ],
                total,
            )

    def list_guild_invitations(
        self,
        uow: AbstractUnitOfWork,
        guild_id: uuid.UUID,
        actor_id: uuid.UUID,
        status: Optional[GuildInvitationStatus],
        offset: int,
        limit: int,
    ) -> Tuple[List[GuildInvitationSchema], int]:
        with uow:
            mem = self.guild_repo.get_membership(uow, guild_id, actor_id)
            if mem is None or mem.role not in (GuildRole.LEADER, GuildRole.OFFICER):
                raise ForbiddenException(
                    "Only guild leaders or officers can view guild invitations.",
                    code="GUILD_PERMISSION_DENIED",
                )
            rows, total = self.guild_repo.list_invitations_for_guild(
                uow, guild_id, status, offset, limit
            )
            return ([GuildInvitationSchema.model_validate(r) for r in rows], total)

    def expire_due_invitations(
        self,
        uow: AbstractUnitOfWork,
        now: Optional[datetime] = None,
        limit: int = 100,
    ) -> int:
        """Expire past-due PENDING guild invitations idempotently using CAS transitions."""
        current_time = now or datetime.now(timezone.utc)
        expired_count = 0
        with uow:
            due = self.guild_repo.list_due_invitations(uow, current_time, limit=limit)
            for inv in due:
                if self.guild_repo.claim_invitation_transition(
                    uow, inv.id, GuildInvitationStatus.EXPIRED, current_time
                ):
                    expired_count += 1
                    uow.collect_event(
                        DomainEvent(
                            event_type=EventType.GUILD_INVITATION_EXPIRED,
                            user_id=inv.invitee_id,
                            source="GuildService",
                            data={
                                "invitation_id": str(inv.id),
                                "guild_id": str(inv.guild_id),
                            },
                        )
                    )
        return expired_count
