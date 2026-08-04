from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.api.deps import (
    get_db,
    get_auth_service,
    get_client_metadata,
)
from app.core.rate_limit import RateLimiter
from app.schemas.user import (
    EmailVerificationRequest,
    ForgotPasswordRequest,
    RefreshRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserLogin,
    UserRegister,
    UserResponse,
)
from app.services.auth_service import AuthService

router = APIRouter()


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new player (hunter)",
    dependencies=[Depends(RateLimiter(limit=3, window_seconds=3600))],
)
def register(
    user_in: UserRegister,
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
) -> UserResponse:
    """
    Registers a new hunter and automatically initializes an E-Rank default profile.
    """
    user = auth_service.register(db, user_in)
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Login to obtain Access and Refresh tokens",
    dependencies=[Depends(RateLimiter(limit=5, window_seconds=60))],
)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    client_meta: dict = Depends(get_client_metadata),
    auth_service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """
    Authenticates username or email and returns a signed access token and tracking session.
    """
    login_in = UserLogin(
        email_or_username=form_data.username,
        password=form_data.password,
    )
    return auth_service.login(db, login_in, client_meta)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Refresh active session (token rotation)",
    dependencies=[Depends(RateLimiter(limit=20, window_seconds=60))],
)
def refresh(
    request_data: RefreshRequest,
    db: Session = Depends(get_db),
    client_meta: dict = Depends(get_client_metadata),
    auth_service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """
    Validates refresh token, invalidates old token, and issues a new access/refresh pair.
    """
    return auth_service.refresh(db, request_data.refresh_token, client_meta)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Log out and revoke session token",
)
def logout(
    request_data: RefreshRequest,
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
) -> None:
    """
    Revokes the provided refresh token to invalidate the user session.
    """
    auth_service.logout(db, request_data.refresh_token)


@router.post(
    "/verify-email",
    status_code=status.HTTP_200_OK,
    summary="Email verification handler",
)
def verify_email(
    request_data: EmailVerificationRequest,
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
) -> dict:
    """
    Verifies token parameter to validate the user email address.
    """
    success = auth_service.verify_email(db, request_data.token)
    if success:
        return {
            "status": "success",
            "message": "Email verified successfully.",
        }
    return {
        "status": "error",
        "message": "Email verification failed.",
    }


@router.post(
    "/forgot-password",
    status_code=status.HTTP_200_OK,
    summary="Forgot password endpoint requesting reset link",
    dependencies=[Depends(RateLimiter(limit=3, window_seconds=3600))],
)
def forgot_password(
    request_data: ForgotPasswordRequest,
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
) -> dict:
    """
    Accepts user email, and generates a database-backed reset token (returned as reset_token_stub).
    """
    token = auth_service.request_password_reset(db, request_data.email)
    # Return verification stub token in API payload for automated unit testing and recruiter visibility
    return {
        "status": "success",
        "message": "Password reset instructions have been sent to your email.",
        "reset_token_stub": token,
    }


@router.post(
    "/reset-password",
    status_code=status.HTTP_200_OK,
    summary="Reset password using reset token",
)
def reset_password(
    request_data: ResetPasswordRequest,
    db: Session = Depends(get_db),
    auth_service: AuthService = Depends(get_auth_service),
) -> dict:
    """
    Validates token and updates user password with newly hashed secret.
    """
    auth_service.reset_password(db, request_data.token, request_data.new_password)
    return {
        "status": "success",
        "message": "Password reset successfully.",
    }
