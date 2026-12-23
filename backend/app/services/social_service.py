"""Domain services for Player Discovery, Privacy, Friendships, and Blocking (Sprint 7 Module 4)."""

import logging
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy.exc import IntegrityError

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
    FriendRequest,
    FriendRequestStatus,
    PlayerBlock,
    ProfileVisibility,
)
from app.models.user import Profile, User, UserRole
from app.repositories.guild_repository import GuildRepository
from app.repositories.social_repository import SocialRepository
from app.schemas.social import (
    FriendRequestSchema,
    FriendshipSchema,
    PlayerBlockSchema,
    PrivacySettingsSchema,
    PublicPlayerProfileSchema,
)

logger = logging.getLogger(__name__)


def _to_visibility(value: str | ProfileVisibility | None) -> ProfileVisibility:
    if isinstance(value, ProfileVisibility):
        return value
    try:
        return ProfileVisibility(value or "PUBLIC")
    except ValueError:
        return ProfileVisibility.PUBLIC


def _build_profile_dto(
    user: User, profile: Optional[Profile], restricted: bool
) -> PublicPlayerProfileSchema:
    vis = _to_visibility(profile.profile_visibility if profile else None)
    if restricted or profile is None:
        return PublicPlayerProfileSchema(
            user_id=user.id,
            username=user.username,
            profile_visibility=vis,
            is_restricted=restricted,
            created_at=user.created_at,
        )
    return PublicPlayerProfileSchema(
        user_id=user.id,
        username=user.username,
        profile_visibility=vis,
        bio=profile.bio,
        level=profile.level,
        rank=profile.rank,
        class_type=profile.class_type.value,
        title=profile.title,
        guild=profile.guild,
        power_score=profile.power_score,
        status=profile.status.value,
        streak=profile.streak,
        is_restricted=False,
        created_at=user.created_at,
    )


class SocialService:
    """Orchestrates player discovery, privacy rules, friendships, and blocking."""

    def __init__(
        self,
        social_repo: SocialRepository | None = None,
        guild_repo: GuildRepository | None = None,
    ) -> None:
        self.social_repo = social_repo or SocialRepository()
        self.guild_repo = guild_repo or GuildRepository()

    # ---- Player Discovery & Privacy ----

    def search_players(
        self,
        uow: AbstractUnitOfWork,
        viewer: Optional[User],
        query: Optional[str],
        offset: int,
        limit: int,
    ) -> Tuple[List[PublicPlayerProfileSchema], int]:
        with uow:
            viewer_id = viewer.id if viewer is not None else None
            is_admin = viewer is not None and viewer.role == UserRole.ADMIN
            rows, total = self.social_repo.search_players(
                uow=uow,
                viewer_id=viewer_id,
                query=query,
                offset=offset,
                limit=limit,
                include_private_for_admin=is_admin,
            )
            result: List[PublicPlayerProfileSchema] = []
            for target_user, profile in rows:
                restricted = False
                if not is_admin and viewer_id != target_user.id:
                    vis = _to_visibility(profile.profile_visibility)
                    if vis == ProfileVisibility.PRIVATE:
                        restricted = True
                    elif vis == ProfileVisibility.FRIENDS_ONLY:
                        restricted = viewer_id is None or not self.social_repo.are_friends(
                            uow, viewer_id, target_user.id
                        )
                result.append(_build_profile_dto(target_user, profile, restricted))
            return result, total

    def get_player_profile(
        self,
        uow: AbstractUnitOfWork,
        target_user_id: uuid.UUID,
        viewer: Optional[User] = None,
    ) -> PublicPlayerProfileSchema:
        """Retrieve a player's profile while strictly enforcing privacy and block rules."""
        with uow:
            found = self.social_repo.get_user_with_profile(uow, target_user_id)
            if found is None:
                raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")
            target_user, profile = found
            if not target_user.is_active:
                raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")

            is_self = viewer is not None and viewer.id == target_user.id
            is_admin = viewer is not None and viewer.role == UserRole.ADMIN

            if viewer is not None and not is_self and not is_admin:
                if self.social_repo.is_blocked_either_way(uow, viewer.id, target_user.id):
                    # Generic 404 prevents leaking block state
                    raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")

            vis = _to_visibility(profile.profile_visibility if profile else None)
            restricted = False
            if not is_self and not is_admin:
                if vis == ProfileVisibility.PRIVATE:
                    restricted = True
                elif vis == ProfileVisibility.FRIENDS_ONLY:
                    restricted = viewer is None or not self.social_repo.are_friends(
                        uow, viewer.id, target_user.id
                    )

            return _build_profile_dto(target_user, profile, restricted)

    def get_privacy_settings(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> PrivacySettingsSchema:
        with uow:
            found = self.social_repo.get_user_with_profile(uow, user_id)
            if found is None or found[1] is None:
                raise NotFoundException("Profile not found.", code="PROFILE_NOT_FOUND")
            profile = found[1]
            return PrivacySettingsSchema(
                profile_visibility=_to_visibility(profile.profile_visibility),
                bio=profile.bio,
            )

    def update_privacy_settings(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        profile_visibility: Optional[ProfileVisibility] = None,
        bio: Optional[str] = None,
    ) -> PrivacySettingsSchema:
        with uow:
            found = self.social_repo.get_user_with_profile(uow, user_id)
            if found is None or found[1] is None:
                raise NotFoundException("Profile not found.", code="PROFILE_NOT_FOUND")
            profile = found[1]
            if profile_visibility is not None:
                profile.profile_visibility = profile_visibility.value
            if bio is not None:
                profile.bio = bio.strip() or None
            uow.flush()
            return PrivacySettingsSchema(
                profile_visibility=_to_visibility(profile.profile_visibility),
                bio=profile.bio,
            )

    # ---- Blocking ----

    def block_player(
        self,
        uow: AbstractUnitOfWork,
        blocker_id: uuid.UUID,
        blocked_id: uuid.UUID,
        reason: Optional[str] = None,
    ) -> PlayerBlockSchema:
        if blocker_id == blocked_id:
            raise ValidationException(
                "You cannot block yourself.", code="SELF_BLOCK_NOT_ALLOWED"
            )
        now = datetime.now(timezone.utc)
        with uow:
            users = self.social_repo.lock_users_ordered(uow, [blocker_id, blocked_id])
            users_map = {u.id: u for u in users}
            target = users_map.get(blocked_id)
            if target is None or not target.is_active:
                raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")

            existing = self.social_repo.get_block(uow, blocker_id, blocked_id)
            if existing is not None:
                raise ConflictException(
                    "Player is already blocked.", code="ALREADY_BLOCKED"
                )

            block = PlayerBlock(
                blocker_id=blocker_id,
                blocked_id=blocked_id,
                reason=reason.strip() if reason else None,
            )
            self.social_repo.create_block(uow, block)
            try:
                uow.flush()
            except IntegrityError:
                raise ConflictException(
                    "Player is already blocked.", code="ALREADY_BLOCKED"
                )

            # Enforce blocking consistently across friendships, friend requests, and direct guild invites
            removed_friends = self.social_repo.delete_friendship(
                uow, blocker_id, blocked_id
            )
            cancelled_reqs = self.social_repo.cancel_pending_requests_between(
                uow, blocker_id, blocked_id, now
            )
            cancelled_invites = self.guild_repo.cancel_pending_invitations_between_users(
                uow, blocker_id, blocked_id, now
            )

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.PLAYER_BLOCKED,
                    user_id=blocker_id,
                    source="SocialService",
                    data={
                        "blocked_id": str(blocked_id),
                        "removed_friendship": bool(removed_friends),
                        "cancelled_requests": cancelled_reqs,
                        "cancelled_guild_invitations": cancelled_invites,
                    },
                )
            )
            if removed_friends:
                uow.collect_event(
                    DomainEvent(
                        event_type=EventType.FRIENDSHIP_REMOVED,
                        user_id=blocker_id,
                        source="SocialService",
                        data={
                            "friend_id": str(blocked_id),
                            "reason": "player_blocked",
                        },
                    )
                )

            return PlayerBlockSchema(
                id=block.id,
                blocker_id=block.blocker_id,
                blocked_id=block.blocked_id,
                blocked_username=target.username,
                reason=block.reason,
                created_at=block.created_at,
            )

    def unblock_player(
        self, uow: AbstractUnitOfWork, blocker_id: uuid.UUID, blocked_id: uuid.UUID
    ) -> None:
        with uow:
            deleted = self.social_repo.delete_block(uow, blocker_id, blocked_id)
            if deleted == 0:
                raise NotFoundException("Block record not found.", code="BLOCK_NOT_FOUND")
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.PLAYER_UNBLOCKED,
                    user_id=blocker_id,
                    source="SocialService",
                    data={"unblocked_id": str(blocked_id)},
                )
            )

    def list_blocked_players(
        self, uow: AbstractUnitOfWork, blocker_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[PlayerBlockSchema], int]:
        with uow:
            rows, total = self.social_repo.list_blocked_by_user(
                uow, blocker_id, offset, limit
            )
            items = [
                PlayerBlockSchema(
                    id=blk.id,
                    blocker_id=blk.blocker_id,
                    blocked_id=blk.blocked_id,
                    blocked_username=user.username if user else None,
                    reason=blk.reason,
                    created_at=blk.created_at,
                )
                for blk, user in rows
            ]
            return items, total

    # ---- Friendships ----

    def send_friend_request(
        self,
        uow: AbstractUnitOfWork,
        sender_id: uuid.UUID,
        recipient_id: uuid.UUID,
        message: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> FriendRequestSchema:
        if sender_id == recipient_id:
            raise ValidationException(
                "You cannot send a friend request to yourself.",
                code="SELF_FRIEND_REQUEST",
            )
        with uow:
            if idempotency_key:
                existing_idem = self.social_repo.get_friend_request_by_idempotency(
                    uow, sender_id, idempotency_key
                )
                if existing_idem is not None:
                    if existing_idem.recipient_id != recipient_id:
                        raise ConflictException(
                            "Idempotency key already used for a different recipient.",
                            code="IDEMPOTENCY_KEY_CONFLICT",
                        )
                    return FriendRequestSchema.model_validate(existing_idem)

            users = self.social_repo.lock_users_ordered(uow, [sender_id, recipient_id])
            users_map = {u.id: u for u in users}
            sender = users_map.get(sender_id)
            recipient = users_map.get(recipient_id)
            if recipient is None or not recipient.is_active:
                raise NotFoundException("Player not found.", code="PLAYER_NOT_FOUND")

            if self.social_repo.is_blocked_either_way(uow, sender_id, recipient_id):
                # Generic failure message avoids revealing who blocked whom
                raise ForbiddenException(
                    "Unable to send friend request to this player.",
                    code="FRIEND_REQUEST_RESTRICTED",
                )

            if self.social_repo.are_friends(uow, sender_id, recipient_id):
                raise ConflictException(
                    "You are already friends with this player.",
                    code="ALREADY_FRIENDS",
                )

            existing_pending = self.social_repo.get_pending_request_between(
                uow, sender_id, recipient_id
            )
            if existing_pending is not None:
                raise ConflictException(
                    "A pending friend request already exists between these players.",
                    code="FRIEND_REQUEST_EXISTS",
                )

            req = FriendRequest(
                sender_id=sender_id,
                recipient_id=recipient_id,
                status=FriendRequestStatus.PENDING,
                message=message.strip() if message else None,
                idempotency_key=idempotency_key,
            )
            self.social_repo.save_friend_request(uow, req)
            try:
                uow.flush()
            except IntegrityError:
                raise ConflictException(
                    "Duplicate or conflicting friend request.",
                    code="FRIEND_REQUEST_EXISTS",
                )

            uow.collect_event(
                DomainEvent(
                    event_type=EventType.FRIEND_REQUEST_CREATED,
                    user_id=sender_id,
                    source="SocialService",
                    data={
                        "request_id": str(req.id),
                        "recipient_id": str(recipient_id),
                    },
                )
            )
            return FriendRequestSchema(
                id=req.id,
                sender_id=req.sender_id,
                recipient_id=req.recipient_id,
                sender_username=sender.username if sender else None,
                recipient_username=recipient.username,
                status=req.status,
                message=req.message,
                created_at=req.created_at,
                resolved_at=req.resolved_at,
            )

    def accept_friend_request(
        self, uow: AbstractUnitOfWork, request_id: uuid.UUID, actor_id: uuid.UUID
    ) -> FriendRequestSchema:
        now = datetime.now(timezone.utc)
        with uow:
            req = self.social_repo.get_friend_request(uow, request_id, for_update=True)
            if req is None:
                raise NotFoundException(
                    "Friend request not found.", code="FRIEND_REQUEST_NOT_FOUND"
                )
            if req.recipient_id != actor_id:
                raise ForbiddenException(
                    "Only the recipient can accept this friend request.",
                    code="FRIEND_REQUEST_FORBIDDEN",
                )
            if req.status != FriendRequestStatus.PENDING:
                raise ConflictException(
                    f"Friend request is already {req.status.value}.",
                    code="FRIEND_REQUEST_RESOLVED",
                )
            if self.social_repo.is_blocked_either_way(uow, req.sender_id, req.recipient_id):
                raise ForbiddenException(
                    "Unable to accept this friend request.",
                    code="FRIEND_REQUEST_RESTRICTED",
                )

            if not self.social_repo.claim_request_transition(
                uow, req.id, FriendRequestStatus.ACCEPTED, now
            ):
                raise ConflictException(
                    "Friend request has already been resolved.",
                    code="FRIEND_REQUEST_RESOLVED",
                )

            if not self.social_repo.are_friends(uow, req.sender_id, req.recipient_id):
                self.social_repo.create_friendship(uow, req.sender_id, req.recipient_id)
                try:
                    uow.flush()
                except IntegrityError:
                    # Another concurrent transition already inserted the canonical pair
                    raise ConflictException(
                        "Friendship already exists.", code="ALREADY_FRIENDS"
                    )

            req.status = FriendRequestStatus.ACCEPTED
            req.resolved_at = now
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.FRIEND_REQUEST_ACCEPTED,
                    user_id=actor_id,
                    source="SocialService",
                    data={
                        "request_id": str(req.id),
                        "sender_id": str(req.sender_id),
                        "recipient_id": str(req.recipient_id),
                    },
                )
            )
            return FriendRequestSchema.model_validate(req)

    def reject_friend_request(
        self, uow: AbstractUnitOfWork, request_id: uuid.UUID, actor_id: uuid.UUID
    ) -> FriendRequestSchema:
        now = datetime.now(timezone.utc)
        with uow:
            req = self.social_repo.get_friend_request(uow, request_id, for_update=True)
            if req is None:
                raise NotFoundException(
                    "Friend request not found.", code="FRIEND_REQUEST_NOT_FOUND"
                )
            if req.recipient_id != actor_id:
                raise ForbiddenException(
                    "Only the recipient can reject this friend request.",
                    code="FRIEND_REQUEST_FORBIDDEN",
                )
            if not self.social_repo.claim_request_transition(
                uow, req.id, FriendRequestStatus.REJECTED, now
            ):
                raise ConflictException(
                    f"Friend request is already {req.status.value}.",
                    code="FRIEND_REQUEST_RESOLVED",
                )
            req.status = FriendRequestStatus.REJECTED
            req.resolved_at = now
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.FRIEND_REQUEST_REJECTED,
                    user_id=actor_id,
                    source="SocialService",
                    data={"request_id": str(req.id), "sender_id": str(req.sender_id)},
                )
            )
            return FriendRequestSchema.model_validate(req)

    def cancel_friend_request(
        self, uow: AbstractUnitOfWork, request_id: uuid.UUID, actor_id: uuid.UUID
    ) -> FriendRequestSchema:
        now = datetime.now(timezone.utc)
        with uow:
            req = self.social_repo.get_friend_request(uow, request_id, for_update=True)
            if req is None:
                raise NotFoundException(
                    "Friend request not found.", code="FRIEND_REQUEST_NOT_FOUND"
                )
            if req.sender_id != actor_id:
                raise ForbiddenException(
                    "Only the sender can cancel this friend request.",
                    code="FRIEND_REQUEST_FORBIDDEN",
                )
            if not self.social_repo.claim_request_transition(
                uow, req.id, FriendRequestStatus.CANCELLED, now
            ):
                raise ConflictException(
                    f"Friend request is already {req.status.value}.",
                    code="FRIEND_REQUEST_RESOLVED",
                )
            req.status = FriendRequestStatus.CANCELLED
            req.resolved_at = now
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.FRIEND_REQUEST_CANCELLED,
                    user_id=actor_id,
                    source="SocialService",
                    data={
                        "request_id": str(req.id),
                        "recipient_id": str(req.recipient_id),
                    },
                )
            )
            return FriendRequestSchema.model_validate(req)

    def remove_friendship(
        self, uow: AbstractUnitOfWork, actor_id: uuid.UUID, friend_id: uuid.UUID
    ) -> None:
        with uow:
            deleted = self.social_repo.delete_friendship(uow, actor_id, friend_id)
            if deleted == 0:
                raise NotFoundException(
                    "Friendship not found.", code="FRIENDSHIP_NOT_FOUND"
                )
            uow.collect_event(
                DomainEvent(
                    event_type=EventType.FRIENDSHIP_REMOVED,
                    user_id=actor_id,
                    source="SocialService",
                    data={"friend_id": str(friend_id), "reason": "user_removed"},
                )
            )

    def list_incoming_requests(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[FriendRequestSchema], int]:
        with uow:
            rows, total = self.social_repo.list_incoming_requests(
                uow, user_id, offset, limit
            )
            return (
                [
                    FriendRequestSchema(
                        id=r.id,
                        sender_id=r.sender_id,
                        recipient_id=r.recipient_id,
                        sender_username=u.username if u else None,
                        status=r.status,
                        message=r.message,
                        created_at=r.created_at,
                        resolved_at=r.resolved_at,
                    )
                    for r, u in rows
                ],
                total,
            )

    def list_outgoing_requests(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[FriendRequestSchema], int]:
        with uow:
            rows, total = self.social_repo.list_outgoing_requests(
                uow, user_id, offset, limit
            )
            return (
                [
                    FriendRequestSchema(
                        id=r.id,
                        sender_id=r.sender_id,
                        recipient_id=r.recipient_id,
                        recipient_username=u.username if u else None,
                        status=r.status,
                        message=r.message,
                        created_at=r.created_at,
                        resolved_at=r.resolved_at,
                    )
                    for r, u in rows
                ],
                total,
            )

    def list_friends(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[FriendshipSchema], int]:
        with uow:
            rows, total = self.social_repo.list_friends(uow, user_id, offset, limit)
            return (
                [
                    FriendshipSchema(
                        friendship_id=fr.id,
                        friend_id=u.id,
                        username=u.username,
                        level=p.level if p else None,
                        rank=p.rank if p else None,
                        class_type=p.class_type.value if p else None,
                        guild=p.guild if p else None,
                        title=p.title if p else None,
                        friends_since=fr.created_at,
                    )
                    for fr, u, p in rows
                ],
                total,
            )
