"""Centralized shared Redis ConnectionPool and reusable client management."""

import logging
import threading
import time
from typing import Optional, Tuple

import redis

from app.core.config import settings

logger = logging.getLogger(__name__)

_PoolKey = Tuple[str, int, float, float]

_lock = threading.Lock()
_pool: Optional[redis.ConnectionPool] = None
_client: Optional[redis.Redis] = None
_pool_key: Optional[_PoolKey] = None


def _current_pool_key() -> _PoolKey:
    return (
        settings.REDIS_URL,
        max(1, int(settings.REDIS_MAX_CONNECTIONS)),
        float(settings.REDIS_SOCKET_CONNECT_TIMEOUT),
        float(settings.REDIS_SOCKET_TIMEOUT),
    )


def get_redis_pool() -> redis.ConnectionPool:
    """Return the shared Redis ConnectionPool, recreating only if config changes."""
    global _pool, _client, _pool_key
    desired_key = _current_pool_key()
    with _lock:
        if _pool is not None and _pool_key == desired_key:
            return _pool

        old_pool = _pool
        url, max_connections, connect_timeout, socket_timeout = desired_key
        new_pool = redis.ConnectionPool.from_url(
            url,
            max_connections=max_connections,
            socket_connect_timeout=connect_timeout,
            socket_timeout=socket_timeout,
            health_check_interval=30,
        )
        _pool = new_pool
        _client = redis.Redis(connection_pool=new_pool)
        _pool_key = desired_key

    if old_pool is not None:
        try:
            old_pool.disconnect(inuse_connections=False)
        except Exception:
            logger.debug("Error disconnecting superseded Redis pool.", exc_info=True)
    return new_pool


def get_redis_client() -> redis.Redis:
    """Return the reusable synchronous Redis client bound to the shared pool."""
    global _client
    desired_key = _current_pool_key()
    with _lock:
        if _client is not None and _pool_key == desired_key:
            return _client

    pool = get_redis_pool()
    with _lock:
        if _client is None or _pool_key != desired_key:
            _client = redis.Redis(connection_pool=pool)
        return _client


def init_redis_pool() -> redis.ConnectionPool:
    """Eagerly initialize the shared Redis pool during application startup."""
    return get_redis_pool()


def close_redis_pool() -> None:
    """Gracefully close idle pooled Redis connections without disrupting active requests."""
    global _pool, _client, _pool_key
    with _lock:
        old_pool = _pool
        _pool = None
        _client = None
        _pool_key = None

    if old_pool is not None:
        try:
            old_pool.disconnect(inuse_connections=False)
        except Exception:
            logger.debug("Error closing shared Redis pool on shutdown.", exc_info=True)


def ping_redis() -> Tuple[bool, float | None]:
    """Ping Redis through the shared pool and return ``(healthy, latency_ms)``."""
    start = time.perf_counter()
    try:
        client = get_redis_client()
        client.ping()
        return (True, (time.perf_counter() - start) * 1000)
    except Exception:
        return (False, None)
