"""Structured value object for policy access evaluation decisions."""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class AccessDecision:
    """Immutable access decision returned by security and domain policies."""

    granted: bool
    reason: Optional[str] = None
    code: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def allow(
        cls,
        reason: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "AccessDecision":
        """Construct a granted decision."""
        return cls(granted=True, reason=reason, metadata=metadata or {})

    @classmethod
    def deny(
        cls,
        reason: str,
        code: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "AccessDecision":
        """Construct a denied decision."""
        return cls(granted=False, reason=reason, code=code, metadata=metadata or {})
