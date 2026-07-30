"""Pure domain engine managing loot tables, drop chance rolls, and item generation."""

import random
from dataclasses import dataclass
from typing import List, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.equipment import LootDropRule, LootTable


@dataclass
class LootDropResultItem:
    rule: LootDropRule
    quantity: int


class LootEngine:
    """Pure domain engine calculating loot drop outcomes."""

    def roll_loot(
        self,
        loot_table: LootTable,
        streak_multiplier: float = 1.0,
        luck_modifier: float = 1.0,
        rng_seed: Optional[int] = None,
    ) -> EngineResult[List[LootDropResultItem]]:
        """Roll items from a loot table applying streak and luck multipliers to drop chances."""
        if rng_seed is not None:
            random.seed(rng_seed)

        dropped: List[LootDropResultItem] = []

        for rule in loot_table.drop_rules:
            adjusted_chance = min(1.0, rule.drop_chance * streak_multiplier * luck_modifier)
            roll = random.random()

            if roll <= adjusted_chance:
                qty = random.randint(rule.min_quantity, rule.max_quantity)
                dropped.append(LootDropResultItem(rule=rule, quantity=qty))

        return EngineResult.ok(data=dropped)
