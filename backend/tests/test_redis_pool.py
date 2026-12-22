"""Targeted tests for shared Redis ConnectionPool lifecycle and reuse."""

import time
from unittest.mock import MagicMock, patch

from app.core import rate_limit, redis_client, security
from app.core.config import settings


def teardown_function() -> None:
    redis_client.close_redis_pool()
    rate_limit.reset_rate_limits()
    security.reset_revoked_tokens()


def test_shared_pool_and_client_are_reused():
    pool_a = redis_client.get_redis_pool()
    pool_b = redis_client.get_redis_pool()
    assert pool_a is pool_b

    client_a = redis_client.get_redis_client()
    client_b = redis_client.get_redis_client()
    assert client_a is client_b
    assert client_a.connection_pool is pool_a


def test_pool_recreates_when_redis_url_changes(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0")
    pool_1 = redis_client.get_redis_pool()

    with patch.object(pool_1, "disconnect") as mock_disconnect:
        monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6380/1")
        pool_2 = redis_client.get_redis_pool()

    assert pool_2 is not pool_1
    mock_disconnect.assert_called_once_with(inuse_connections=False)


def test_close_redis_pool_disconnects_gracefully():
    pool = redis_client.init_redis_pool()
    with patch.object(pool, "disconnect") as mock_disconnect:
        redis_client.close_redis_pool()
    mock_disconnect.assert_called_once_with(inuse_connections=False)

    # Re-acquiring after close creates a fresh pool
    new_pool = redis_client.get_redis_pool()
    assert new_pool is not pool


def test_ping_redis_healthy_and_unavailable():
    mock_client = MagicMock()
    mock_client.ping.return_value = True
    with patch("app.core.redis_client.get_redis_client", return_value=mock_client):
        ok, latency = redis_client.ping_redis()
    assert ok is True
    assert latency is not None and latency >= 0.0

    mock_client.ping.side_effect = ConnectionError("redis down")
    with patch("app.core.redis_client.get_redis_client", return_value=mock_client):
        ok_down, latency_down = redis_client.ping_redis()
    assert ok_down is False
    assert latency_down is None


def test_rate_limiter_uses_shared_redis_client(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "production")
    mock_pipe = MagicMock()
    mock_pipe.execute.return_value = [1, -1]
    mock_client = MagicMock()
    mock_client.pipeline.return_value = mock_pipe

    with patch("app.core.rate_limit.get_redis_client", return_value=mock_client) as mock_get:
        res = rate_limit._check_redis_limit("rate:127.0.0.1:/api/v1/test", limit=5, window_seconds=60)

    assert res == (True, 60)
    mock_get.assert_called_once()
    mock_client.expire.assert_called_once_with("rate:127.0.0.1:/api/v1/test", 60)


def test_token_revocation_uses_shared_redis_client(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "production")
    mock_client = MagicMock()
    mock_client.exists.return_value = 1

    with patch("app.core.security.get_redis_client", return_value=mock_client) as mock_get:
        security.revoke_access_token_jti("jti-pool-test", time.time() + 120)
        revoked = security.is_access_token_revoked("jti-pool-test")

    assert revoked is True
    assert mock_get.call_count == 2
    mock_client.set.assert_called_once()
    mock_client.exists.assert_called_once_with("revoked_jti:jti-pool-test")
