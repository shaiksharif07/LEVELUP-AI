import hashlib
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from jose import jwt

from app.core.config import settings
from app.core.redis_client import get_redis_client

# Bounded in-memory revoked JTI fallback store: {jti: expiry_epoch}
_revoked_jtis: Dict[str, float] = {}
MAX_REVOKED_JTIS = 50_000

# Bounded in-memory per-user password-change revocation watermark: {user_id: cutoff_epoch}
_user_revoked_after: Dict[str, float] = {}
MAX_USER_REVOKED_ENTRIES = 50_000


def reset_revoked_tokens() -> None:
    """Clear in-memory revoked token JTIs and user watermarks (used in tests)."""
    _revoked_jtis.clear()
    _user_revoked_after.clear()


def revoke_user_access_tokens(user_id: str, cutoff_epoch: float | None = None) -> None:
    """Invalidate all access tokens issued at or before cutoff_epoch for a user.

    Uses Redis (shared across workers) when available, with a bounded in-memory fallback.
    """
    cutoff = float(time.time() if cutoff_epoch is None else cutoff_epoch)
    ttl = max(60, int(settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60) + 60)

    if settings.ENV.strip().lower() not in ("test", "testing"):
        try:
            client = get_redis_client()
            client.set(f"pwd_changed_at:{user_id}", str(cutoff), ex=ttl)
            return
        except Exception:
            pass

    if len(_user_revoked_after) >= MAX_USER_REVOKED_ENTRIES:
        oldest = next(iter(_user_revoked_after))
        _user_revoked_after.pop(oldest, None)
    _user_revoked_after[user_id] = cutoff


def is_user_access_token_revoked(user_id: str, token_iat: float | int | None) -> bool:
    """Return True if a user's access token was issued before their last password change/reset."""
    cutoff: float | None = None
    if settings.ENV.strip().lower() not in ("test", "testing"):
        try:
            client = get_redis_client()
            raw = client.get(f"pwd_changed_at:{user_id}")
            if raw is not None:
                cutoff = float(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
            else:
                return False
        except Exception:
            pass

    if cutoff is None:
        cutoff = _user_revoked_after.get(user_id)
    if cutoff is None:
        return False
    if token_iat is None:
        return True
    return float(token_iat) <= cutoff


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
            client = get_redis_client()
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
            client = get_redis_client()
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
    now_dt = datetime.now(timezone.utc)
    if expires_delta:
        expire = now_dt + expires_delta
    else:
        expire = now_dt + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode = {
        "sub": subject,
        "iat": now_dt.timestamp(),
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
