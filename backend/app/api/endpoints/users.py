import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import (
    RequireRole,
    get_auth_service,
    get_current_user,
    get_db,
    get_security_repository,
)
from app.core.exceptions import NotFoundException
from app.models.user import User, UserRole
from app.repositories.auth_repository import SecurityRepository
from app.schemas.user import ChangePasswordRequest, SessionResponse, UserResponse
from app.services.auth_service import AuthService

router = APIRouter()


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get current user details and profile stats",
)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """
    Returns full details for the authenticated user, including level and statistics.
    """
    return UserResponse.model_validate(current_user)


@router.get(
    "/admin-only",
    response_model=dict,
    summary="Example admin-only endpoint to demonstrate RBAC",
)
def admin_only(
    current_user: User = Depends(RequireRole([UserRole.ADMIN])),
) -> dict:
    """
    Returns welcome message for the authenticated Admin (S-Rank Hunter).
    """
    return {
        "status": "success",
        "message": f"Welcome, Admin {current_user.username}! Access granted to Hunter Association Console.",
    }


@router.get(
    "/admin/security/dashboard",
    response_model=dict,
    summary="Hunter Association Monitoring Center (Metrics Dashboard)",
)
def security_dashboard(
    db: Session = Depends(get_db),
    sec_repo: SecurityRepository = Depends(get_security_repository),
    current_user: User = Depends(RequireRole([UserRole.ADMIN])),
) -> dict:
    """
    Displays the security metrics dashboard from the Hunter Association Monitoring Center.
    Requires Admin privileges.
    """
    return sec_repo.get_dashboard_metrics(db)


@router.post(
    "/change-password",
    response_model=dict,
    summary="Change user password securely",
)
def change_password(
    request: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
) -> dict:
    """
    Updates the authenticated user's password after verifying their current password.
    """
    auth_service.change_password(
        db=db,
        user_id=current_user.id,
        current_password=request.current_password,
        new_password=request.new_password,
    )
    return {
        "status": "success",
        "message": "Password updated successfully."
    }


@router.get(
    "/sessions",
    response_model=list[SessionResponse],
    summary="List active client sessions (devices)",
)
def list_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    security_repo: SecurityRepository = Depends(get_security_repository),
) -> list[SessionResponse]:
    """
    Returns a list of all active sessions and metadata (OS, browser, IP) for the current user.
    """
    sessions = security_repo.get_active_sessions_by_user(db, current_user.id)
    return [SessionResponse.model_validate(s) for s in sessions]


@router.post(
    "/sessions/revoke-all",
    response_model=dict,
    summary="Revoke all active sessions (logout all devices)",
)
def revoke_all_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    security_repo: SecurityRepository = Depends(get_security_repository),
) -> dict:
    """
    Invalidates all active sessions and refresh tokens for this user.
    """
    security_repo.revoke_all_user_sessions(db, current_user.id)
    return {
        "status": "success",
        "message": "All sessions revoked successfully."
    }


@router.delete(
    "/sessions/{session_id}",
    response_model=dict,
    summary="Revoke a specific active session (logout specific device)",
)
def revoke_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    security_repo: SecurityRepository = Depends(get_security_repository),
) -> dict:
    """
    Invalidates a specific active session and its refresh tokens. Ensures the user owns the target session.
    """
    session = security_repo.get_session_by_id(db, session_id)
    if not session or session.user_id != current_user.id:
        raise NotFoundException("Session not found or access denied.")
        
    security_repo.revoke_session(db, session_id)
    return {
        "status": "success",
        "message": f"Session {session_id} has been revoked."
    }
