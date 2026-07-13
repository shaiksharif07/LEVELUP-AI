from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    RequireRole,
    get_db,
    get_security_repository,
)
from app.models.user import User, UserRole
from app.repositories.auth_repository import SecurityRepository
from app.schemas.user import UserResponse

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
    return current_user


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
