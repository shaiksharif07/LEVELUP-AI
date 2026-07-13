import time
from typing import Dict, List
from fastapi import Request

from app.core.exceptions import RateLimitException

# Global in-memory limit store for local execution/unit tests
# Key: "rate:{ip}:{endpoint}", Value: list of epoch timestamps
_in_memory_limits: Dict[str, List[float]] = {}


def reset_rate_limits() -> None:
    """
    Clears all tracking keys from rate limiter memory.
    Used principally in test fixtures.
    """
    _in_memory_limits.clear()


class RateLimiter:
    """
    FastAPI dependency that enforces rate limits using a sliding window algorithm.
    Configurable to support various request rates and time windows.
    """

    def __init__(self, limit: int, window_seconds: int = 60):
        self.limit = limit
        self.window_seconds = window_seconds

    def __call__(self, request: Request) -> None:
        client_ip = request.client.host if request.client else "unknown"
        endpoint = request.url.path
        limit_key = f"rate:{client_ip}:{endpoint}"

        now = time.time()
        
        # Clean older entries
        timestamps = _in_memory_limits.get(limit_key, [])
        timestamps = [t for t in timestamps if now - t < self.window_seconds]

        if len(timestamps) >= self.limit:
            retry_after = int(self.window_seconds - (now - timestamps[0]))
            raise RateLimitException(
                message=f"Rate limit exceeded. Please try again in {retry_after} seconds.",
                details={"retry_after": retry_after},
            )

        timestamps.append(now)
        _in_memory_limits[limit_key] = timestamps
