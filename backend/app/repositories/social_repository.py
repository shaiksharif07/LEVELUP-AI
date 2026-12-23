"""Repository for player discovery, friendships, and blocking (Sprint 7 Module 4)."""

import uuid
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import and_, delete, func, or_, select, update

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.social import (
    FriendRequest,
    FriendRequestStatus,
    Friendship,
    PlayerBlock,
)
from app.models.user import Profile, User


def canonical_pair(a: uuid.UUID, b: uuid.UUID) -> Tuple[uuid.UUID, uuid.UUID]:
    """Return deterministic (low, high) ordering for undirected user pairs."""
    return (a, b) if a < b else (b, a)


class SocialRepository:
    """Data access layer for discovery, friendships, friend requests, and blocks."""

    def get_user_with_profile(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> Optional[Tuple[User, Optional[Profile]]]:
        row = uow.db.execute(
            select(User, Profile)
            .outerjoin(Profile, Profile.user_id == User.id)
            .where(User.id == user_id)
        ).first()
        if row is None:
            return None
        return (row[0], row[1])

    def lock_users_ordered(
        self, uow: AbstractUnitOfWork, user_ids: List[uuid.UUID]
    ) -> List[User]:
        if not user_ids:
            return []
        ordered = sorted(set(user_ids))
        stmt = select(User).where(User.id.in_(ordered)).order_by(User.id.asc())
        bind = uow.db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return list(uow.db.execute(stmt).scalars().all())

    def search_players(
        self,
        uow: AbstractUnitOfWork,
        viewer_id: Optional[uuid.UUID],
        query: Optional[str],
        offset: int,
        limit: int,
        include_private_for_admin: bool = False,
    ) -> Tuple[List[Tuple[User, Profile]], int]:
        """Search active players, excluding blocked users and respecting visibility."""
        stmt = (
            select(User, Profile)
            .join(Profile, Profile.user_id == User.id)
            .where(User.is_active.is_(True))
        )

        if query:
            q_clean = query.strip().lower()
            pattern = f"%{q_clean}%"
            stmt = stmt.where(
                or_(
                    func.lower(User.username).like(pattern),
                    func.lower(Profile.guild).like(pattern),
                    func.lower(Profile.title).like(pattern),
                )
            )

        if viewer_id is not None:
            # Exclude users blocked by viewer OR blocking viewer (no leakage)
            blocked_subq = select(PlayerBlock.blocked_id).where(
                PlayerBlock.blocker_id == viewer_id
            )
            blocker_subq = select(PlayerBlock.blocker_id).where(
                PlayerBlock.blocked_id == viewer_id
            )
            stmt = stmt.where(
                User.id.not_in(blocked_subq),
                User.id.not_in(blocker_subq),
            )

        if not include_private_for_admin:
            if viewer_id is None:
                stmt = stmt.where(Profile.profile_visibility == "PUBLIC")
            else:
                stmt = stmt.where(
                    or_(
                        User.id == viewer_id,
                        Profile.profile_visibility == "PUBLIC",
                        Profile.profile_visibility == "FRIENDS_ONLY",
                    )
                )

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int(uow.db.execute(count_stmt).scalar_one() or 0)

        rows = uow.db.execute(
            stmt.order_by(Profile.level.desc(), User.username.asc(), User.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1]) for r in rows], total)

    # ---- Blocks ----

    def get_block(
        self, uow: AbstractUnitOfWork, blocker_id: uuid.UUID, blocked_id: uuid.UUID
    ) -> Optional[PlayerBlock]:
        return (
            uow.db.execute(
                select(PlayerBlock).where(
                    PlayerBlock.blocker_id == blocker_id,
                    PlayerBlock.blocked_id == blocked_id,
                )
            )
            .scalars()
            .first()
        )

    def is_blocked_either_way(
        self, uow: AbstractUnitOfWork, user_a: uuid.UUID, user_b: uuid.UUID
    ) -> bool:
        hit = (
            uow.db.execute(
                select(PlayerBlock.id).where(
                    or_(
                        and_(
                            PlayerBlock.blocker_id == user_a,
                            PlayerBlock.blocked_id == user_b,
                        ),
                        and_(
                            PlayerBlock.blocker_id == user_b,
                            PlayerBlock.blocked_id == user_a,
                        ),
                    )
                )
            )
            .scalars()
            .first()
        )
        return hit is not None

    def create_block(
        self, uow: AbstractUnitOfWork, block: PlayerBlock
    ) -> PlayerBlock:
        uow.db.add(block)
        return block

    def delete_block(
        self, uow: AbstractUnitOfWork, blocker_id: uuid.UUID, blocked_id: uuid.UUID
    ) -> int:
        res = uow.db.execute(
            delete(PlayerBlock).where(
                PlayerBlock.blocker_id == blocker_id,
                PlayerBlock.blocked_id == blocked_id,
            )
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def list_blocked_by_user(
        self, uow: AbstractUnitOfWork, blocker_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[Tuple[PlayerBlock, Optional[User]]], int]:
        total = int(
            uow.db.execute(
                select(func.count())
                .select_from(PlayerBlock)
                .where(PlayerBlock.blocker_id == blocker_id)
            ).scalar_one()
            or 0
        )
        rows = uow.db.execute(
            select(PlayerBlock, User)
            .outerjoin(User, User.id == PlayerBlock.blocked_id)
            .where(PlayerBlock.blocker_id == blocker_id)
            .order_by(PlayerBlock.created_at.desc(), PlayerBlock.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1]) for r in rows], total)

    # ---- Friend Requests ----

    def get_friend_request(
        self,
        uow: AbstractUnitOfWork,
        request_id: uuid.UUID,
        for_update: bool = False,
    ) -> Optional[FriendRequest]:
        stmt = select(FriendRequest).where(FriendRequest.id == request_id)
        if for_update:
            bind = uow.db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
        return uow.db.execute(stmt).scalars().first()

    def get_pending_request_between(
        self, uow: AbstractUnitOfWork, user_a: uuid.UUID, user_b: uuid.UUID
    ) -> Optional[FriendRequest]:
        return (
            uow.db.execute(
                select(FriendRequest).where(
                    FriendRequest.status == FriendRequestStatus.PENDING,
                    or_(
                        and_(
                            FriendRequest.sender_id == user_a,
                            FriendRequest.recipient_id == user_b,
                        ),
                        and_(
                            FriendRequest.sender_id == user_b,
                            FriendRequest.recipient_id == user_a,
                        ),
                    ),
                )
            )
            .scalars()
            .first()
        )

    def get_friend_request_by_idempotency(
        self, uow: AbstractUnitOfWork, sender_id: uuid.UUID, idempotency_key: str
    ) -> Optional[FriendRequest]:
        return (
            uow.db.execute(
                select(FriendRequest).where(
                    FriendRequest.sender_id == sender_id,
                    FriendRequest.idempotency_key == idempotency_key,
                )
            )
            .scalars()
            .first()
        )

    def save_friend_request(
        self, uow: AbstractUnitOfWork, req: FriendRequest
    ) -> FriendRequest:
        uow.db.add(req)
        return req

    def claim_request_transition(
        self,
        uow: AbstractUnitOfWork,
        request_id: uuid.UUID,
        target_status: FriendRequestStatus,
        resolved_at: datetime,
    ) -> bool:
        """Atomically transition a PENDING friend request via CAS UPDATE."""
        res = uow.db.execute(
            update(FriendRequest)
            .where(
                FriendRequest.id == request_id,
                FriendRequest.status == FriendRequestStatus.PENDING,
            )
            .values(
                status=target_status,
                resolved_at=resolved_at,
                updated_at=resolved_at,
            )
        )
        return int(res.rowcount or 0) == 1  # type: ignore[attr-defined]

    def cancel_pending_requests_between(
        self,
        uow: AbstractUnitOfWork,
        user_a: uuid.UUID,
        user_b: uuid.UUID,
        now: datetime,
    ) -> int:
        res = uow.db.execute(
            update(FriendRequest)
            .where(
                FriendRequest.status == FriendRequestStatus.PENDING,
                or_(
                    and_(
                        FriendRequest.sender_id == user_a,
                        FriendRequest.recipient_id == user_b,
                    ),
                    and_(
                        FriendRequest.sender_id == user_b,
                        FriendRequest.recipient_id == user_a,
                    ),
                ),
            )
            .values(
                status=FriendRequestStatus.CANCELLED,
                resolved_at=now,
                updated_at=now,
            )
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def list_incoming_requests(
        self, uow: AbstractUnitOfWork, recipient_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[Tuple[FriendRequest, Optional[User]]], int]:
        total = int(
            uow.db.execute(
                select(func.count())
                .select_from(FriendRequest)
                .where(
                    FriendRequest.recipient_id == recipient_id,
                    FriendRequest.status == FriendRequestStatus.PENDING,
                )
            ).scalar_one()
            or 0
        )
        rows = uow.db.execute(
            select(FriendRequest, User)
            .outerjoin(User, User.id == FriendRequest.sender_id)
            .where(
                FriendRequest.recipient_id == recipient_id,
                FriendRequest.status == FriendRequestStatus.PENDING,
            )
            .order_by(FriendRequest.created_at.desc(), FriendRequest.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1]) for r in rows], total)

    def list_outgoing_requests(
        self, uow: AbstractUnitOfWork, sender_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[Tuple[FriendRequest, Optional[User]]], int]:
        total = int(
            uow.db.execute(
                select(func.count())
                .select_from(FriendRequest)
                .where(
                    FriendRequest.sender_id == sender_id,
                    FriendRequest.status == FriendRequestStatus.PENDING,
                )
            ).scalar_one()
            or 0
        )
        rows = uow.db.execute(
            select(FriendRequest, User)
            .outerjoin(User, User.id == FriendRequest.recipient_id)
            .where(
                FriendRequest.sender_id == sender_id,
                FriendRequest.status == FriendRequestStatus.PENDING,
            )
            .order_by(FriendRequest.created_at.desc(), FriendRequest.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1]) for r in rows], total)

    # ---- Friendships ----

    def get_friendship(
        self, uow: AbstractUnitOfWork, user_a: uuid.UUID, user_b: uuid.UUID
    ) -> Optional[Friendship]:
        low, high = canonical_pair(user_a, user_b)
        return (
            uow.db.execute(
                select(Friendship).where(
                    Friendship.user_low_id == low,
                    Friendship.user_high_id == high,
                )
            )
            .scalars()
            .first()
        )

    def are_friends(
        self, uow: AbstractUnitOfWork, user_a: uuid.UUID, user_b: uuid.UUID
    ) -> bool:
        if user_a == user_b:
            return False
        return self.get_friendship(uow, user_a, user_b) is not None

    def create_friendship(
        self, uow: AbstractUnitOfWork, user_a: uuid.UUID, user_b: uuid.UUID
    ) -> Friendship:
        low, high = canonical_pair(user_a, user_b)
        friendship = Friendship(user_low_id=low, user_high_id=high)
        uow.db.add(friendship)
        return friendship

    def delete_friendship(
        self, uow: AbstractUnitOfWork, user_a: uuid.UUID, user_b: uuid.UUID
    ) -> int:
        low, high = canonical_pair(user_a, user_b)
        res = uow.db.execute(
            delete(Friendship).where(
                Friendship.user_low_id == low,
                Friendship.user_high_id == high,
            )
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    def list_friends(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, offset: int, limit: int
    ) -> Tuple[List[Tuple[Friendship, User, Optional[Profile]]], int]:
        base = (
            select(Friendship, User, Profile)
            .join(
                User,
                or_(
                    and_(
                        Friendship.user_low_id == user_id,
                        User.id == Friendship.user_high_id,
                    ),
                    and_(
                        Friendship.user_high_id == user_id,
                        User.id == Friendship.user_low_id,
                    ),
                ),
            )
            .outerjoin(Profile, Profile.user_id == User.id)
            .where(User.is_active.is_(True))
        )
        total = int(
            uow.db.execute(
                select(func.count()).select_from(base.subquery())
            ).scalar_one()
            or 0
        )
        rows = uow.db.execute(
            base.order_by(Friendship.created_at.desc(), User.username.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return ([(r[0], r[1], r[2]) for r in rows], total)
