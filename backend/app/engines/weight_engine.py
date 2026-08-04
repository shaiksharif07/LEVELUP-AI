"""Pure domain engine managing total inventory weight, encumbrance states, and penalties."""

from dataclasses import dataclass
from enum import Enum
from typing import List

from app.core.shared.results.engine_result import EngineResult
from app.models.user import InventoryItem


class EncumbranceState(str, Enum):
    NORMAL = "normal"
    LIGHT = "light"
    HEAVY = "heavy"
    OVERBURDENED = "overburdened"
    IMMOBILIZED = "immobilized"


@dataclass
class WeightEvaluationResult:
    total_weight: float
    max_weight: float
    weight_percentage: float
    state: EncumbranceState
    movement_speed_penalty: float
    combat_speed_penalty: float


class WeightEngine:
    """Pure domain engine evaluating inventory weight and movement/combat penalties."""

    def calculate_total_weight(self, items: List[InventoryItem]) -> float:
        """Calculate total weight of active inventory items."""
        total = 0.0
        for item in items:
            if item.deleted_at is None:
                total += item.weight * item.quantity
        return round(total, 2)

    def evaluate_encumbrance(
        self, total_weight: float, max_weight: float
    ) -> EngineResult[WeightEvaluationResult]:
        """Evaluate weight thresholds and calculate speed/combat penalties."""
        if max_weight <= 0:
            max_weight = 100.0

        pct = (total_weight / max_weight) * 100.0

        if pct <= 75.0:
            state = EncumbranceState.NORMAL
            movement_penalty = 0.0
            combat_penalty = 0.0
        elif pct <= 100.0:
            state = EncumbranceState.LIGHT
            movement_penalty = 0.10
            combat_penalty = 0.05
        elif pct <= 125.0:
            state = EncumbranceState.HEAVY
            movement_penalty = 0.30
            combat_penalty = 0.15
        elif pct <= 150.0:
            state = EncumbranceState.OVERBURDENED
            movement_penalty = 0.60
            combat_penalty = 0.35
        else:
            state = EncumbranceState.IMMOBILIZED
            movement_penalty = 1.0
            combat_penalty = 0.75

        res = WeightEvaluationResult(
            total_weight=total_weight,
            max_weight=max_weight,
            weight_percentage=round(pct, 2),
            state=state,
            movement_speed_penalty=movement_penalty,
            combat_speed_penalty=combat_penalty,
        )
        return EngineResult.ok(data=res)
