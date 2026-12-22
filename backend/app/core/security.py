import hashlib
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict

import redis
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from jose import jwt

from app.core.config import settings

# Bounded in-memory revoked JTI fallback store: {jti: expiry_epoch}
_revoked_jtis: Dict[str, float] = {}
MAX_REVOKED_JTIS = 50_000


def reset_revoked_tokens() -> None:
    """Clear in-memory revoked token JTIs (used in tests)."""
    _revoked_jtis.clear()


def _prune_revoked_jtis(now: float) -> None:
    expired = [jti for jti, exp in _revoked_jtis.items() if exp <= now]
    for jti in expired:
        _revoked_jtis.pop(jti, None)
    if len(_revoked_jtis) >= MAX_REVOKED_JTIS:
        oldest = next(iter(_revoked_jtis))
        _revoked_jtis.pop(oldest, None)


def revoke_access_token_jti(jti: str, expires_at_epoch: float) -> None:
    """Revoke a JWT access token JTI until its expiry time (Redis-backed when available)."""
    now = time.time()
    ttl = int(expires_at_epoch - now)
    if ttl <= 0:
        return

    if settings.ENV.strip().lower() not in ("test", "testing"):
        try:
            client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
            client.set(f"revoked_jti:{jti}", "1", ex=ttl)
            return
        except Exception:
            pass

    if len(_revoked_jtis) >= MAX_REVOKED_JTIS:
        _prune_revoked_jtis(now)
    _revoked_jtis[jti] = expires_at_epoch


def is_access_token_revoked(jti: str) -> bool:
    """Check whether a JWT access token JTI has been revoked."""
    if settings.ENV.strip().lower() not in ("test", "testing"):
        try:
            client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
            if client.exists(f"revoked_jti:{jti}"):
                return True
            return False
        except Exception:
            pass

    exp = _revoked_jtis.get(jti)
    if exp is None:
        return False
    if exp <= time.time():
        _revoked_jtis.pop(jti, None)
        return False
    return True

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
