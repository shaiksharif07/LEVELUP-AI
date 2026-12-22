"""Pure domain engine managing loot tables, drop chance rolls, procedural affixes, and item generation."""

import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.equipment import LootDropRule, LootTable, Rarity


class LootSource(str, Enum):
    DUNGEON = "dungeon"
    BOSS = "boss"
    MONSTER = "monster"
    QUEST = "quest"
    CHEST = "chest"
    ACHIEVEMENT = "achievement"
    SEASON = "season"
    EVENT = "event"
    NPC = "npc"


@dataclass
class LootContext:
    source: LootSource
    source_id: str
    hunter_level: int = 1
    streak_multiplier: float = 1.0
    luck_modifier: float = 1.0
    difficulty_multiplier: float = 1.0
    rng_seed: Optional[int] = None


@dataclass
class LootDropResultItem:
    rule: LootDropRule
    quantity: int
    rolled_rarity: Rarity = Rarity.COMMON
    procedural_affixes: List[Dict[str, Any]] = field(default_factory=list)


class LootEngine:
    """Pure domain engine calculating loot drop outcomes, rarity weights, and procedural affixes."""

    def roll_loot(
        self,
        loot_table: LootTable,
        streak_multiplier: float = 1.0,
        luck_modifier: float = 1.0,
        rng_seed: Optional[int] = None,
        context: Optional[LootContext] = None,
    ) -> EngineResult[List[LootDropResultItem]]:
        """Roll items from a loot table using an isolated Random instance (thread-safe)."""
        effective_seed = rng_seed if rng_seed is not None else (context.rng_seed if context else None)
        rng = random.Random(effective_seed)

        streak_mult = context.streak_multiplier if context else streak_multiplier
        luck_mod = context.luck_modifier if context else luck_modifier
        diff_mult = context.difficulty_multiplier if context else 1.0

        dropped: List[LootDropResultItem] = []

        for rule in loot_table.drop_rules:
            adjusted_chance = min(1.0, rule.drop_chance * streak_mult * luck_mod * diff_mult)
            roll = rng.random()

            if roll <= adjusted_chance:
                qty = rng.randint(rule.min_quantity, rule.max_quantity)
                affixes = self.generate_procedural_affixes(
                    rule.item_template.rarity if rule.item_template else Rarity.COMMON,
                    rng=rng,
                )
                dropped.append(
                    LootDropResultItem(
                        rule=rule,
                        quantity=qty,
                        rolled_rarity=rule.item_template.rarity if rule.item_template else Rarity.COMMON,
                        procedural_affixes=affixes,
                    )
                )

        return EngineResult.ok(data=dropped)

    def generate_procedural_affixes(
        self,
        rarity: Rarity,
        stat_pool: Optional[List[str]] = None,
        rng: Optional[random.Random] = None,
    ) -> List[Dict[str, Any]]:
        """Generate procedural stat affixes based on item rarity tier."""
        affix_counts = {
            Rarity.COMMON: 0,
            Rarity.UNCOMMON: 1,
            Rarity.RARE: 2,
            Rarity.EPIC: 3,
            Rarity.LEGENDARY: 4,
            Rarity.MYTHIC: 5,
        }
        count = affix_counts.get(rarity, 0)
        if count == 0:
            return []

        local_rng = rng or random.Random()
        available_stats = stat_pool or [
            "strength", "agility", "vitality", "intelligence",
            "critical_chance", "critical_damage", "attack_speed",
        ]

        affixes: List[Dict[str, Any]] = []
        selected_stats = local_rng.sample(available_stats, min(count, len(available_stats)))
        for stat in selected_stats:
            min_v, max_v = (5.0, 25.0) if "chance" not in stat and "speed" not in stat else (0.01, 0.05)
            rolled = round(local_rng.uniform(min_v, max_v), 2)
            affixes.append({
                "affix_type": f"{stat.upper()}_BOOST",
                "stat_name": stat,
                "value": rolled,
                "rolled_value": rolled,
                "min_value": min_v,
                "max_value": max_v,
                "tier": 1 if rarity in [Rarity.COMMON, Rarity.UNCOMMON, Rarity.RARE] else 2,
                "is_percentage": "chance" in stat or "speed" in stat,
            })

        return affixes
