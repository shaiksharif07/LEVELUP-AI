"""Redis 7 integration certification tests.

Requires a live Redis instance via TEST_REDIS_URL (e.g. redis://localhost:6379/0).
Run with: pytest -m integration_redis
"""

import os
import time
import uuid
from unittest.mock import MagicMock, patch

import pytest
import redis

from app.core import rate_limit, security
from app.core.exceptions import RateLimitException

TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "")
pytestmark = [
    pytest.mark.integration_redis,
    pytest.mark.skipif(
        not TEST_REDIS_URL.startswith("redis://"),
        reason="Redis instance not configured (set TEST_REDIS_URL=redis://...).",
    ),
]


@pytest.fixture
def redis_client():
    client = redis.from_url(TEST_REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
    client.ping()
    yield client
    client.close()


def test_redis_rate_limiter_cross_worker_expiry_and_recovery(redis_client):
    """Verify shared Redis rate limits, TTL expiry, and fallback recovery across independent workers."""
    rate_limit.reset_rate_limits()
    unique_path = f"/redis-cert/{uuid.uuid4().hex[:8]}"
    req = MagicMock()
    req.client.host = "203.0.113.10"
    req.url.path = unique_path
    redis_key = f"rate:203.0.113.10:{unique_path}"

    # Two independent RateLimiter instances simulate separate API workers
    worker_a = rate_limit.RateLimiter(limit=2, window_seconds=2)
    worker_b = rate_limit.RateLimiter(limit=2, window_seconds=2)

    with patch.object(rate_limit.settings, "ENV", "production"), patch.object(
        rate_limit.settings, "REDIS_URL", TEST_REDIS_URL
    ):
        worker_a(req)  # count=1
        worker_b(req)  # count=2 (shared across workers!)
        with pytest.raises(RateLimitException):
            worker_a(req)  # count=3 -> blocked!

        ttl = redis_client.ttl(redis_key)
        assert 0 < int(ttl) <= 2

        # Wait for window expiry -> automatically allowed again
        time.sleep(2.2)
        worker_b(req)

        # Simulate transient Redis outage -> falls back to bounded memory without crashing
        with patch.object(rate_limit, "get_redis_client", side_effect=ConnectionError("down")):
            worker_a(req)

        # Automatic recovery once Redis returns
        redis_client.delete(redis_key)
        worker_a(req)

    redis_client.delete(redis_key)


def test_redis_jwt_jti_revocation_shared_across_workers_and_ttl(redis_client):
    """Verify JWT JTI revocations persist in Redis with TTL and expire automatically."""
    jti = f"cert-jti-{uuid.uuid4().hex}"
    redis_key = f"revoked_jti:{jti}"

    with patch.object(security.settings, "ENV", "production"), patch.object(
        security.settings, "REDIS_URL", TEST_REDIS_URL
    ):
        assert security.is_access_token_revoked(jti) is False
        security.revoke_access_token_jti(jti, time.time() + 2.0)

        # Visible immediately to any worker querying Redis
        assert security.is_access_token_revoked(jti) is True
        ttl = redis_client.ttl(redis_key)
        assert 0 < int(ttl) <= 2

        # Automatically expires after TTL
        time.sleep(2.2)
        assert security.is_access_token_revoked(jti) is False


def test_redis_password_change_revocation_shared_across_workers(redis_client):
    """Verify GAP-08 password-change access token watermark is shared across workers via Redis."""
    uid = f"cert-pwd-{uuid.uuid4().hex}"
    redis_key = f"pwd_changed_at:{uid}"
    old_iat = time.time() - 5.0

    with patch.object(security.settings, "ENV", "production"), patch.object(
        security.settings, "REDIS_URL", TEST_REDIS_URL
    ):
        assert security.is_user_access_token_revoked(uid, old_iat) is False
        security.revoke_user_access_tokens(uid)

        # Clear local in-memory dict to prove check reads from Redis (simulating another worker)
        security.reset_revoked_tokens()
        assert security.is_user_access_token_revoked(uid, old_iat) is True
        assert security.is_user_access_token_revoked(uid, None) is True
        assert security.is_user_access_token_revoked(uid, time.time() + 1.0) is False
        ttl = int(redis_client.ttl(redis_key))
        assert ttl > 0

    redis_client.delete(redis_key)
