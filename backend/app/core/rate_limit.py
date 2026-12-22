"""Rate limiting dependency with Redis multi-worker support and bounded in-memory fallback."""

import logging
import time
from typing import Dict, List

import redis
from fastapi import Request

from app.core.config import settings
from app.core.exceptions import RateLimitException

logger = logging.getLogger(__name__)

# Bounded in-memory fallback store for test/development execution without Redis
_in_memory_limits: Dict[str, List[float]] = {}
MAX_IN_MEMORY_KEYS = 10_000


def reset_rate_limits() -> None:
    """Clear all tracking keys from in-memory rate limiter store (used in tests)."""
    _in_memory_limits.clear()


def _prune_expired_keys(now: float, window_seconds: int) -> None:
    """Evict stale keys when the fallback dict reaches its memory cap."""
    expired_keys = [
        key
        for key, timestamps in _in_memory_limits.items()
        if not timestamps or (now - timestamps[-1] >= window_seconds)
    ]
    for key in expired_keys:
        _in_memory_limits.pop(key, None)
    if len(_in_memory_limits) >= MAX_IN_MEMORY_KEYS:
        # Evict oldest inserted key to strictly cap memory usage
        oldest_key = next(iter(_in_memory_limits))
        _in_memory_limits.pop(oldest_key, None)


def _check_redis_limit(limit_key: str, limit: int, window_seconds: int) -> tuple[bool, int] | None:
    """Attempt atomic Redis fixed-window increment; return None if Redis is unavailable."""
    env = settings.ENV.strip().lower()
    if env in ("test", "testing"):
        return None
    try:
        client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
        pipe = client.pipeline()
        pipe.incr(limit_key)
        pipe.ttl(limit_key)
        count_raw, ttl_raw = pipe.execute()
        count = int(count_raw)
        ttl = int(ttl_raw)
        if count == 1 or ttl < 0:
            client.expire(limit_key, window_seconds)
            ttl = window_seconds
        return (count <= limit, max(1, ttl))
    except Exception:
        return None


class RateLimiter:
    """FastAPI dependency enforcing rate limits via Redis (preferred) or bounded memory."""

    def __init__(self, limit: int, window_seconds: int = 60):
        self.limit = limit
        self.window_seconds = window_seconds

    def __call__(self, request: Request) -> None:
        client_ip = request.client.host if request.client else "unknown"
        endpoint = request.url.path
        limit_key = f"rate:{client_ip}:{endpoint}"

        redis_result = _check_redis_limit(limit_key, self.limit, self.window_seconds)
        if redis_result is not None:
            allowed, retry_after = redis_result
            if not allowed:
                raise RateLimitException(
                    message=f"Rate limit exceeded. Please try again in {retry_after} seconds.",
                    details={"retry_after": retry_after},
                )
            return

        # Bounded in-memory sliding-window fallback
        now = time.time()
        if limit_key not in _in_memory_limits and len(_in_memory_limits) >= MAX_IN_MEMORY_KEYS:
            _prune_expired_keys(now, self.window_seconds)

        timestamps = [t for t in _in_memory_limits.get(limit_key, []) if now - t < self.window_seconds]
        if len(timestamps) >= self.limit:
            retry_after = max(1, int(self.window_seconds - (now - timestamps[0])))
            _in_memory_limits[limit_key] = timestamps
            raise RateLimitException(
                message=f"Rate limit exceeded. Please try again in {retry_after} seconds.",
                details={"retry_after": retry_after},
            )

        timestamps.append(now)
        _in_memory_limits[limit_key] = timestamps
