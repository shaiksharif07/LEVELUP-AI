"""Pure domain engine calculating derived combat statistics and Hunter Power Score."""

from dataclasses import dataclass, field
from typing import Dict, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.hunter import AttributeType


@dataclass
class CalculatedStats:
    """Read-only container holding derived combat stats calculated on demand."""

    attack_power: int
    magic_power: int
    defense: int
    magic_defense: int
    max_hp: int
    max_mp: int
    critical_chance: float
    critical_damage: float
    accuracy: float
    evasion: float
    attack_speed: float
    power_score: int
    attribute_totals: Dict[str, int] = field(default_factory=dict)


class StatCalculationEngine:
    """Pure domain engine governing derived stat calculations.

    Calculation order (Sprint 8 Module 2):
    1. Base + progression attributes (`HunterAttributeModel.base_value + bonus_value`,
       or level-scaled defaults `10 + max(0, level - 1)` with `LUCK=10` when no records exist).
    2. Validated equipment bonuses from `EquipmentEngine.calculate_effective_combat_bonuses()`
       (owned, non-deleted, equipped, slot-compatible, deduplicated by item/affix ID,
       enchant clamped `[0, 15]` at `+5%`/level, durability tiers `0.0` / `0.5` / `1.0`).
       `HunterAttributeModel.equipment_bonus` is NOT added alongside live equipped gear
       to prevent double-counting.
    3. Title bonuses and active buff bonuses (`HunterAttributeModel.buff_bonus`).
    4. Derived combat stats with integer truncation on additive pools and clamped/rounded
       floating-point rates (`critical_chance` `[0.05, 0.80]`, `critical_damage` `[1.50, 3.50]`,
       `accuracy` `[0.80, 0.999]`, `evasion` `[0.05, 0.50]`, `attack_speed` `[1.0, 2.5]`).
    """

    def calculate_stats(
        self,
        attributes: Dict[AttributeType, int],
        equipment_bonuses: Optional[Dict[str, int]] = None,
        title_bonuses: Optional[Dict[str, int]] = None,
        buff_bonuses: Optional[Dict[str, int]] = None,
    ) -> EngineResult[CalculatedStats]:
        """Compute all derived combat statistics from base attributes, equipment, titles, and active buffs."""
        eq = equipment_bonuses or {}
        tb = title_bonuses or {}
        bb = buff_bonuses or {}

        # Resolve total attribute values
        str_val = attributes.get(AttributeType.STRENGTH, 10) + eq.get("strength", 0) + tb.get("strength", 0) + bb.get("strength", 0)
        agi_val = attributes.get(AttributeType.AGILITY, 10) + eq.get("agility", 0) + tb.get("agility", 0) + bb.get("agility", 0)
        vit_val = attributes.get(AttributeType.VITALITY, 10) + eq.get("vitality", 0) + tb.get("vitality", 0) + bb.get("vitality", 0)
        int_val = attributes.get(AttributeType.INTELLIGENCE, 10) + eq.get("intelligence", 0) + tb.get("intelligence", 0) + bb.get("intelligence", 0)
        per_val = attributes.get(AttributeType.PERCEPTION, 10) + eq.get("perception", 0) + tb.get("perception", 0) + bb.get("perception", 0)
        luk_val = attributes.get(AttributeType.LUCK, 10) + eq.get("luck", 0) + tb.get("luck", 0) + bb.get("luck", 0)

        # Derived stat formulas
        attack_power = int(str_val * 5 + agi_val * 2) + eq.get("attack_power", 0) + bb.get("attack_power", 0)
        magic_power = int(int_val * 6 + per_val * 2) + eq.get("magic_power", 0) + bb.get("magic_power", 0)

        defense = int(vit_val * 4 + str_val * 1) + eq.get("defense", 0) + bb.get("defense", 0)
        magic_defense = int(int_val * 3 + vit_val * 2) + eq.get("magic_defense", 0) + bb.get("magic_defense", 0)

        max_hp = int(100 + vit_val * 25 + str_val * 5) + eq.get("hp", 0) + bb.get("hp", 0)
        max_mp = int(50 + int_val * 20 + per_val * 5) + eq.get("mp", 0) + bb.get("mp", 0)

        # Cap critical chance between 5% and 80%
        base_crit_chance = 0.05 + (agi_val * 0.002) + (luk_val * 0.001)
        critical_chance = round(min(0.80, max(0.05, base_crit_chance)), 4)

        # Cap critical damage multiplier between 1.5x and 3.5x
        base_crit_damage = 1.50 + (per_val * 0.005)
        critical_damage = round(min(3.50, max(1.50, base_crit_damage)), 2)

        # Cap accuracy between 80% and 99.9%
        base_accuracy = 0.80 + (per_val * 0.001) + (agi_val * 0.0005)
        accuracy = round(min(0.999, max(0.80, base_accuracy)), 4)

        # Cap evasion between 5% and 50%
        base_evasion = 0.05 + (agi_val * 0.0015) + (luk_val * 0.001)
        evasion = round(min(0.50, max(0.05, base_evasion)), 4)

        # Cap attack speed multiplier between 1.0x and 2.5x
        base_speed = 1.0 + (agi_val * 0.004)
        attack_speed = round(min(2.50, max(1.0, base_speed)), 2)

        # Comprehensive Hunter Power Score formula
        power_score = int(
            attack_power * 1.2
            + magic_power * 1.2
            + defense * 0.8
            + magic_defense * 0.8
            + max_hp * 0.1
            + max_mp * 0.1
            + eq.get("power", 0)
        )

        attribute_totals = {
            "strength": str_val,
            "agility": agi_val,
            "vitality": vit_val,
            "intelligence": int_val,
            "perception": per_val,
            "luck": luk_val,
        }

        stats = CalculatedStats(
            attack_power=attack_power,
            magic_power=magic_power,
            defense=defense,
            magic_defense=magic_defense,
            max_hp=max_hp,
            max_mp=max_mp,
            critical_chance=critical_chance,
            critical_damage=critical_damage,
            accuracy=accuracy,
            evasion=evasion,
            attack_speed=attack_speed,
            power_score=power_score,
            attribute_totals=attribute_totals,
        )

        return EngineResult.ok(data=stats)
