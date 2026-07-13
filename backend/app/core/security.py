import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from jose import jwt

from app.core.config import settings

# Initialize Argon2id password hasher with standard parameters
ph = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verifies a plain password against the Argon2id hash.
    """
    try:
        return ph.verify(hashed_password, plain_password)
    except VerifyMismatchError:
        return False


def get_password_hash(password: str) -> str:
    """
    Generates an Argon2id hash for the given password.
    """
    return ph.hash(password)


def create_access_token(subject: str, role: str, expires_delta: timedelta | None = None) -> str:
    """
    Generates a signed JWT access token containing subject (user_id), role, type, and jti claim.
    """
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode = {
        "sub": subject,
        "exp": expire,
        "role": role,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "scopes": ["player:read", "player:write"] if role == "player" else ["*"]
    }
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return encoded_jwt


def generate_secure_token() -> str:
    """
    Generates a cryptographically secure random URL-safe token.
    Used for refresh tokens, verification tokens, and password reset tokens.
    """
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """
    Generates a SHA-256 hash of a token for secure database storage.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
