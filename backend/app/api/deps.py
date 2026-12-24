import uuid
from typing import Generator

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.exceptions import AuthenticationException, ForbiddenException
from app.core.security import is_access_token_revoked, is_user_access_token_revoked
from app.models.user import User, UserRole
from app.repositories.auth_repository import SecurityRepository, UserRepository

# Extract bearer token from authorization headers
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def get_db() -> Generator[Session, None, None]:
    """
    Yields request-scoped SQLAlchemy session transactions.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_user_repository() -> UserRepository:
    return UserRepository()


def get_security_repository() -> SecurityRepository:
    return SecurityRepository()


async def get_current_user(
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
    user_repo: UserRepository = Depends(get_user_repository),
) -> User:
    """
    Decodes JWT token, validates access purpose claim, extracts user ID, and retrieves active user.
    """
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
        user_id_str: str | None = payload.get("sub")
        token_type: str | None = payload.get("type")
        jti: str | None = payload.get("jti")

        # Guard against using refresh token or password reset token as access token
        if user_id_str is None or token_type != "access":
            raise AuthenticationException("Could not validate credentials.")

        if jti and is_access_token_revoked(jti):
            raise AuthenticationException("Token has been revoked.")

        if is_user_access_token_revoked(user_id_str, payload.get("iat")):
            raise AuthenticationException("Session invalidated due to password change. Please log in again.")

        user_id = uuid.UUID(user_id_str)
    except (JWTError, ValueError):
        raise AuthenticationException("Could not validate credentials.")

    user = user_repo.get_by_id(db, user_id)
    if not user:
        raise AuthenticationException("Could not validate credentials.")
    if not user.is_active:
        raise ForbiddenException("Inactive user profile.")
    return user


class RequireRole:
    """
    Role-Based Access Control validator dependency injection.
    """
    def __init__(self, allowed_roles: list[UserRole]):
        self.allowed_roles = allowed_roles

    def __call__(self, current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in self.allowed_roles:
            raise ForbiddenException("You do not have permission to access this resource.")
        return current_user


def get_client_metadata(request: Request) -> dict:
    """
    Helper dependency to parse browser, OS, and device metadata from request headers.
    """
    user_agent = request.headers.get("User-Agent", "Unknown UA").lower()
    
    # 1. Device category
    if "mobile" in user_agent or "android" in user_agent or "iphone" in user_agent:
        device = "Mobile"
    elif "tablet" in user_agent or "ipad" in user_agent:
        device = "Tablet"
    else:
        device = "Desktop"

    # 2. Browser detection
    if "edge" in user_agent or "edg" in user_agent:
        browser = "Edge"
    elif "chrome" in user_agent:
        browser = "Chrome"
    elif "safari" in user_agent:
        browser = "Safari"
    elif "firefox" in user_agent:
        browser = "Firefox"
    else:
        browser = "Unknown Browser"

    # 3. OS detection
    if "windows" in user_agent:
        os = "Windows"
    elif "iphone" in user_agent or "ipad" in user_agent:
        os = "iOS"
    elif "android" in user_agent:
        os = "Android"
    elif "macintosh" in user_agent or "mac os" in user_agent:
        os = "macOS"
    elif "linux" in user_agent:
        os = "Linux"
    else:
        os = "Unknown OS"

    # 4. IP lookup (taking X-Forwarded-For if behind a proxy)
    ip_address = request.client.host if request.client else "127.0.0.1"
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        ip_address = forwarded.split(",")[0].strip()

    return {
        "device_name": device,
        "browser": browser,
        "os": os,
        "ip_address": ip_address,
        "country": "Localhost" if ip_address in ("127.0.0.1", "::1") else "Unknown",
    }


def get_auth_service(
    user_repo: UserRepository = Depends(get_user_repository),
    security_repo: SecurityRepository = Depends(get_security_repository),
):
    from app.services.auth_service import AuthService
    return AuthService(user_repo, security_repo)
