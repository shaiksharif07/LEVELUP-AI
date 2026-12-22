"""Structured reward context metadata model for calculative multipliers."""

from typing import Any, Dict

from pydantic import BaseModel, Field


class RewardContext(BaseModel):
    """Reward context containing scalars and audit metadata."""

    source: str
    streak_multiplier: float = 1.0
    difficulty_multiplier: float = 1.0
    rank_bonus: float = 1.0
    metadata: Dict[str, Any] = Field(default_factory=dict)
