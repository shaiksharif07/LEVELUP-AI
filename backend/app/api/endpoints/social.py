"""FastAPI REST endpoints for Player Discovery, Privacy, Friendships, and Blocking (Sprint 7 Module 4)."""

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_user_repository
from app.api.responses import (
    build_pagination,
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.config import settings
from app.core.rate_limit import RateLimiter
from app.core.security import is_access_token_revoked
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.user import User
from app.repositories.auth_repository import UserRepository
from app.schemas.common import ApiEnvelope
from app.schemas.social import (
    BlockListResponse,
    BlockPlayerRequest,
    FriendListResponse,
    FriendRequestListResponse,
    FriendRequestSchema,
    PlayerBlockSchema,
    PlayerListResponse,
    PrivacySettingsSchema,
    PublicPlayerProfileSchema,
    SendFriendRequestDTO,
    UpdatePrivacyRequest,
)
from app.services.social_service import SocialService

players_router = APIRouter()
friends_router = APIRouter()
blocks_router = APIRouter()

_optional_oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def get_social_service() -> SocialService:
    return SocialService()


def get_optional_user(
    db: Session = Depends(get_db),
    token: Optional[str] = Depends(_optional_oauth2),
    user_repo: UserRepository = Depends(get_user_repository),
) -> Optional[User]:
    if not token:
        return None
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
        user_id_str: Optional[str] = payload.get("sub")
        token_type: Optional[str] = payload.get("type")
        jti: Optional[str] = payload.get("jti")
        if not user_id_str or token_type != "access":
            return None
        if jti and is_access_token_revoked(jti):
            return None
        user_id = uuid.UUID(user_id_str)
    except (JWTError, ValueError):
        return None
    user = user_repo.get_by_id(db, user_id)
    if user is None or not user.is_active:
        return None
    return user


# =====================================================================
# Player Discovery & Privacy (/api/v1/players)
# =====================================================================


@players_router.get(
    "",
    response_model=ApiEnvelope[PlayerListResponse],
    status_code=status.HTTP_200_OK,
    summary="Search discoverable players",
    description="Paginated search over active hunters respecting privacy settings and blocks.",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def search_players(
    request: Request,
    q: Optional[str] = Query(None, max_length=80, description="Search by username, guild, or title"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.search_players(
            uow=uow, viewer=current_user, query=q, offset=offset, limit=page_size
        )
        return success_envelope(
            request,
            PlayerListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@players_router.get(
    "/me/privacy",
    response_model=ApiEnvelope[PrivacySettingsSchema],
    status_code=status.HTTP_200_OK,
    summary="Get authenticated player privacy settings",
    responses=standard_error_responses(),
)
def get_my_privacy(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request, service.get_privacy_settings(uow=uow, user_id=current_user.id)
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@players_router.patch(
    "/me/privacy",
    response_model=ApiEnvelope[PrivacySettingsSchema],
    status_code=status.HTTP_200_OK,
    summary="Update authenticated player privacy settings and bio",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=30, window_seconds=60))],
)
def update_my_privacy(
    request: Request,
    body: UpdatePrivacyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        updated = service.update_privacy_settings(
            uow=uow,
            user_id=current_user.id,
            profile_visibility=body.profile_visibility,
            bio=body.bio,
        )
        return success_envelope(request, updated)
    except Exception as exc:
        return map_domain_exception(request, exc)


@players_router.get(
    "/{user_id}/public",
    response_model=ApiEnvelope[PublicPlayerProfileSchema],
    status_code=status.HTTP_200_OK,
    summary="Get a player's public profile",
    description="Returns public-safe fields only; respects visibility settings and blocking.",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def get_public_player_profile(
    request: Request,
    user_id: uuid.UUID,
    viewer: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.get_player_profile(uow=uow, target_user_id=user_id, viewer=viewer),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@players_router.get(
    "/{user_id}",
    response_model=ApiEnvelope[PublicPlayerProfileSchema],
    status_code=status.HTTP_200_OK,
    summary="Get a player profile (authenticated)",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=60, window_seconds=60))],
)
def get_player_profile(
    request: Request,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.get_player_profile(
                uow=uow, target_user_id=user_id, viewer=current_user
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


# =====================================================================
# Friendships (/api/v1/friends)
# =====================================================================


@friends_router.get(
    "",
    response_model=ApiEnvelope[FriendListResponse],
    status_code=status.HTTP_200_OK,
    summary="List authenticated player's friends",
    responses=standard_error_responses(),
)
def list_friends(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_friends(
            uow=uow, user_id=current_user.id, offset=offset, limit=page_size
        )
        return success_envelope(
            request,
            FriendListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@friends_router.post(
    "/requests",
    response_model=ApiEnvelope[FriendRequestSchema],
    status_code=status.HTTP_201_CREATED,
    summary="Send a friend request",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def send_friend_request(
    request: Request,
    body: SendFriendRequestDTO,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        created = service.send_friend_request(
            uow=uow,
            sender_id=current_user.id,
            recipient_id=body.recipient_id,
            message=body.message,
            idempotency_key=body.idempotency_key,
        )
        return success_envelope(request, created)
    except Exception as exc:
        return map_domain_exception(request, exc)


@friends_router.get(
    "/requests/incoming",
    response_model=ApiEnvelope[FriendRequestListResponse],
    status_code=status.HTTP_200_OK,
    summary="List incoming pending friend requests",
    responses=standard_error_responses(),
)
def list_incoming_requests(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_incoming_requests(
            uow=uow, user_id=current_user.id, offset=offset, limit=page_size
        )
        return success_envelope(
            request,
            FriendRequestListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@friends_router.get(
    "/requests/outgoing",
    response_model=ApiEnvelope[FriendRequestListResponse],
    status_code=status.HTTP_200_OK,
    summary="List outgoing pending friend requests",
    responses=standard_error_responses(),
)
def list_outgoing_requests(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_outgoing_requests(
            uow=uow, user_id=current_user.id, offset=offset, limit=page_size
        )
        return success_envelope(
            request,
            FriendRequestListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@friends_router.post(
    "/requests/{request_id}/accept",
    response_model=ApiEnvelope[FriendRequestSchema],
    status_code=status.HTTP_200_OK,
    summary="Accept an incoming friend request",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def accept_friend_request(
    request: Request,
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.accept_friend_request(
                uow=uow, request_id=request_id, actor_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@friends_router.post(
    "/requests/{request_id}/reject",
    response_model=ApiEnvelope[FriendRequestSchema],
    status_code=status.HTTP_200_OK,
    summary="Reject an incoming friend request",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def reject_friend_request(
    request: Request,
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.reject_friend_request(
                uow=uow, request_id=request_id, actor_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@friends_router.post(
    "/requests/{request_id}/cancel",
    response_model=ApiEnvelope[FriendRequestSchema],
    status_code=status.HTTP_200_OK,
    summary="Cancel an outgoing friend request",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def cancel_friend_request(
    request: Request,
    request_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.cancel_friend_request(
                uow=uow, request_id=request_id, actor_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@friends_router.delete(
    "/{friend_id}",
    response_model=ApiEnvelope[dict],
    status_code=status.HTTP_200_OK,
    summary="Remove an existing friendship",
    responses=standard_error_responses(),
)
def remove_friendship(
    request: Request,
    friend_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        service.remove_friendship(uow=uow, actor_id=current_user.id, friend_id=friend_id)
        return success_envelope(request, {"status": "removed", "friend_id": str(friend_id)})
    except Exception as exc:
        return map_domain_exception(request, exc)


# =====================================================================
# Blocking (/api/v1/blocks)
# =====================================================================


@blocks_router.get(
    "",
    response_model=ApiEnvelope[BlockListResponse],
    status_code=status.HTTP_200_OK,
    summary="List players blocked by the authenticated user",
    responses=standard_error_responses(),
)
def list_blocked_players(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_blocked_players(
            uow=uow, blocker_id=current_user.id, offset=offset, limit=page_size
        )
        return success_envelope(
            request,
            BlockListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@blocks_router.post(
    "",
    response_model=ApiEnvelope[PlayerBlockSchema],
    status_code=status.HTTP_201_CREATED,
    summary="Block a player",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def block_player(
    request: Request,
    body: BlockPlayerRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        created = service.block_player(
            uow=uow,
            blocker_id=current_user.id,
            blocked_id=body.blocked_id,
            reason=body.reason,
        )
        return success_envelope(request, created)
    except Exception as exc:
        return map_domain_exception(request, exc)


@blocks_router.delete(
    "/{blocked_id}",
    response_model=ApiEnvelope[dict],
    status_code=status.HTTP_200_OK,
    summary="Unblock a player",
    responses=standard_error_responses(),
)
def unblock_player(
    request: Request,
    blocked_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: SocialService = Depends(get_social_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        service.unblock_player(
            uow=uow, blocker_id=current_user.id, blocked_id=blocked_id
        )
        return success_envelope(
            request, {"status": "unblocked", "blocked_id": str(blocked_id)}
        )
    except Exception as exc:
        return map_domain_exception(request, exc)
