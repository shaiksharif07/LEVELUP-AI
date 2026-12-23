"""FastAPI REST endpoints for Guilds, Memberships, Roles, and Invitations (Sprint 7 Module 4)."""

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.responses import (
    build_pagination,
    map_domain_exception,
    standard_error_responses,
    success_envelope,
)
from app.core.config import settings
from app.core.rate_limit import RateLimiter
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.social import GuildInvitationStatus
from app.models.user import User
from app.schemas.common import ApiEnvelope
from app.schemas.guild import (
    AssignGuildRoleRequest,
    CreateGuildInvitationRequest,
    CreateGuildRequest,
    GuildInvitationListResponse,
    GuildInvitationSchema,
    GuildListResponse,
    GuildMemberListResponse,
    GuildMemberSchema,
    GuildSchema,
    TransferLeadershipRequest,
    UpdateGuildRequest,
)
from app.services.guild_service import GuildService

router = APIRouter()


def get_guild_service() -> GuildService:
    return GuildService()


@router.post(
    "",
    response_model=ApiEnvelope[GuildSchema],
    status_code=status.HTTP_201_CREATED,
    summary="Create a new guild",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def create_guild(
    request: Request,
    body: CreateGuildRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        guild = service.create_guild(
            uow=uow,
            leader_id=current_user.id,
            name=body.name,
            tag=body.tag,
            description=body.description,
            visibility=body.visibility,
            max_members=body.max_members,
        )
        return success_envelope(request, guild)
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "",
    response_model=ApiEnvelope[GuildListResponse],
    status_code=status.HTTP_200_OK,
    summary="Search public active guilds",
    responses=standard_error_responses(),
)
def search_public_guilds(
    request: Request,
    q: Optional[str] = Query(None, max_length=80),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.search_public_guilds(
            uow=uow, query=q, offset=offset, limit=page_size
        )
        return success_envelope(
            request,
            GuildListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/me",
    response_model=ApiEnvelope[List[GuildSchema]],
    status_code=status.HTTP_200_OK,
    summary="List active guilds the authenticated player belongs to",
    responses=standard_error_responses(),
)
def list_my_guilds(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request, service.list_my_guilds(uow=uow, user_id=current_user.id)
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/invitations",
    response_model=ApiEnvelope[GuildInvitationListResponse],
    status_code=status.HTTP_200_OK,
    summary="List guild invitations received by the authenticated player",
    responses=standard_error_responses(),
)
def list_my_invitations(
    request: Request,
    inv_status: Optional[GuildInvitationStatus] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_my_invitations(
            uow=uow,
            invitee_id=current_user.id,
            status=inv_status,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            GuildInvitationListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/invitations/{invitation_id}/accept",
    response_model=ApiEnvelope[GuildInvitationSchema],
    status_code=status.HTTP_200_OK,
    summary="Accept a guild invitation",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def accept_invitation(
    request: Request,
    invitation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.accept_invitation(
                uow=uow, invitation_id=invitation_id, actor_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/invitations/{invitation_id}/reject",
    response_model=ApiEnvelope[GuildInvitationSchema],
    status_code=status.HTTP_200_OK,
    summary="Reject a guild invitation",
    responses=standard_error_responses(),
)
def reject_invitation(
    request: Request,
    invitation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.reject_invitation(
                uow=uow, invitation_id=invitation_id, actor_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/invitations/{invitation_id}/cancel",
    response_model=ApiEnvelope[GuildInvitationSchema],
    status_code=status.HTTP_200_OK,
    summary="Cancel a pending guild invitation",
    responses=standard_error_responses(),
)
def cancel_invitation(
    request: Request,
    invitation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.cancel_invitation(
                uow=uow, invitation_id=invitation_id, actor_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{guild_id}",
    response_model=ApiEnvelope[GuildSchema],
    status_code=status.HTTP_200_OK,
    summary="Get guild details",
    responses=standard_error_responses(),
)
def get_guild(
    request: Request,
    guild_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.get_guild(uow=uow, guild_id=guild_id, viewer_id=current_user.id),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.patch(
    "/{guild_id}",
    response_model=ApiEnvelope[GuildSchema],
    status_code=status.HTTP_200_OK,
    summary="Update guild metadata or settings",
    responses=standard_error_responses(),
)
def update_guild(
    request: Request,
    guild_id: uuid.UUID,
    body: UpdateGuildRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.update_guild(
                uow=uow,
                guild_id=guild_id,
                actor_id=current_user.id,
                description=body.description,
                visibility=body.visibility,
                max_members=body.max_members,
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{guild_id}/disband",
    response_model=ApiEnvelope[GuildSchema],
    status_code=status.HTTP_200_OK,
    summary="Disband a guild (leader only)",
    responses=standard_error_responses(),
)
def disband_guild(
    request: Request,
    guild_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.disband_guild(uow=uow, guild_id=guild_id, actor_id=current_user.id),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{guild_id}/members",
    response_model=ApiEnvelope[GuildMemberListResponse],
    status_code=status.HTTP_200_OK,
    summary="List guild members",
    responses=standard_error_responses(),
)
def list_guild_members(
    request: Request,
    guild_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_members(
            uow=uow,
            guild_id=guild_id,
            viewer_id=current_user.id,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            GuildMemberListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{guild_id}/join",
    response_model=ApiEnvelope[GuildSchema],
    status_code=status.HTTP_200_OK,
    summary="Join a public guild",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def join_public_guild(
    request: Request,
    guild_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.join_public_guild(
                uow=uow, guild_id=guild_id, user_id=current_user.id
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{guild_id}/leave",
    response_model=ApiEnvelope[dict],
    status_code=status.HTTP_200_OK,
    summary="Leave a guild",
    responses=standard_error_responses(),
)
def leave_guild(
    request: Request,
    guild_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        service.leave_guild(uow=uow, guild_id=guild_id, user_id=current_user.id)
        return success_envelope(request, {"status": "left", "guild_id": str(guild_id)})
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.delete(
    "/{guild_id}/members/{member_user_id}",
    response_model=ApiEnvelope[dict],
    status_code=status.HTTP_200_OK,
    summary="Kick a member from a guild",
    responses=standard_error_responses(),
)
def kick_member(
    request: Request,
    guild_id: uuid.UUID,
    member_user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        service.kick_member(
            uow=uow,
            guild_id=guild_id,
            actor_id=current_user.id,
            target_user_id=member_user_id,
        )
        return success_envelope(
            request,
            {
                "status": "kicked",
                "guild_id": str(guild_id),
                "user_id": str(member_user_id),
            },
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.patch(
    "/{guild_id}/members/{member_user_id}/role",
    response_model=ApiEnvelope[GuildMemberSchema],
    status_code=status.HTTP_200_OK,
    summary="Assign OFFICER or MEMBER role (leader only)",
    responses=standard_error_responses(),
)
def assign_role(
    request: Request,
    guild_id: uuid.UUID,
    member_user_id: uuid.UUID,
    body: AssignGuildRoleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.assign_role(
                uow=uow,
                guild_id=guild_id,
                actor_id=current_user.id,
                target_user_id=member_user_id,
                new_role=body.role,
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{guild_id}/transfer-leadership",
    response_model=ApiEnvelope[GuildSchema],
    status_code=status.HTTP_200_OK,
    summary="Atomically transfer guild leadership",
    responses=standard_error_responses(),
)
def transfer_leadership(
    request: Request,
    guild_id: uuid.UUID,
    body: TransferLeadershipRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.transfer_leadership(
                uow=uow,
                guild_id=guild_id,
                current_leader_id=current_user.id,
                new_leader_id=body.new_leader_id,
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.post(
    "/{guild_id}/invitations",
    response_model=ApiEnvelope[GuildInvitationSchema],
    status_code=status.HTTP_201_CREATED,
    summary="Send a guild invitation",
    responses=standard_error_responses(),
    dependencies=[Depends(RateLimiter(limit=settings.SOCIAL_RATE_LIMIT_PER_MINUTE, window_seconds=60))],
)
def invite_player(
    request: Request,
    guild_id: uuid.UUID,
    body: CreateGuildInvitationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        return success_envelope(
            request,
            service.invite_player(
                uow=uow,
                guild_id=guild_id,
                inviter_id=current_user.id,
                invitee_id=body.invitee_id,
                message=body.message,
                idempotency_key=body.idempotency_key,
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)


@router.get(
    "/{guild_id}/invitations",
    response_model=ApiEnvelope[GuildInvitationListResponse],
    status_code=status.HTTP_200_OK,
    summary="List guild invitations (leader or officer)",
    responses=standard_error_responses(),
)
def list_guild_invitations(
    request: Request,
    guild_id: uuid.UUID,
    inv_status: Optional[GuildInvitationStatus] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: GuildService = Depends(get_guild_service),
):
    uow = SQLAlchemyUnitOfWork(db)
    try:
        offset = (page - 1) * page_size
        items, total = service.list_guild_invitations(
            uow=uow,
            guild_id=guild_id,
            actor_id=current_user.id,
            status=inv_status,
            offset=offset,
            limit=page_size,
        )
        return success_envelope(
            request,
            GuildInvitationListResponse(
                items=items,
                pagination=build_pagination(total=total, page=page, page_size=page_size),
            ),
        )
    except Exception as exc:
        return map_domain_exception(request, exc)
