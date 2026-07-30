"""Pure domain engine governing combat formulas, hit resolution, and damage calculations."""

import random
from dataclasses import dataclass
from typing import Optional

from app.core.shared.results.engine_result import EngineResult


@dataclass
class CombatParticipant:
    """Read-only value object representing combat stats of an attacker or defender."""

    name: str
    attack_power: int
    magic_power: int
    defense: int
    magic_defense: int
    accuracy: float
    evasion: float
    critical_chance: float
    critical_damage: float


@dataclass
class CombatRoundResult:
    """Outcome payload for a resolved combat action."""

    attacker_name: str
    defender_name: str
    is_hit: bool
    is_evaded: bool
    is_critical: bool
    damage_dealt: int
    damage_type: str
    remaining_target_hp: int


class CombatCalculator:
    """Pure mathematical formulas for combat mechanics."""

    @staticmethod
    def calculate_hit_chance(attacker: CombatParticipant, defender: CombatParticipant) -> float:
        """Calculate net hit probability incorporating attacker accuracy and target evasion."""
        net_chance = attacker.accuracy - defender.evasion
        return min(0.999, max(0.10, net_chance))

    @staticmethod
    def calculate_defense_reduction(defense: int) -> float:
        """Calculate asymptotic percentage damage reduction from armor/defense."""
        # 100 defense = 50% damage reduction; 300 defense = 75% reduction
        return defense / (defense + 100.0)

    @staticmethod
    def calculate_physical_damage(
        attacker: CombatParticipant, defender: CombatParticipant, is_critical: bool
    ) -> int:
        """Calculate net physical damage after armor mitigation and critical multiplier."""
        raw_damage = float(attacker.attack_power)
        if is_critical:
            raw_damage *= attacker.critical_damage

        mitigation = CombatCalculator.calculate_defense_reduction(defender.defense)
        net_damage = raw_damage * (1.0 - mitigation)
        return max(1, int(net_damage))

    @staticmethod
    def calculate_magical_damage(
        attacker: CombatParticipant, defender: CombatParticipant, is_critical: bool
    ) -> int:
        """Calculate net magic damage after magic defense mitigation and critical multiplier."""
        raw_damage = float(attacker.magic_power)
        if is_critical:
            raw_damage *= attacker.critical_damage

        mitigation = CombatCalculator.calculate_defense_reduction(defender.magic_defense)
        net_damage = raw_damage * (1.0 - mitigation)
        return max(1, int(net_damage))


class CombatEngine:
    """Pure domain engine orchestrating combat encounters and hit/crit/damage rolls."""

    def execute_combat_round(
        self,
        attacker: CombatParticipant,
        defender: CombatParticipant,
        attack_type: str = "physical",
        target_hp: int = 100,
        rng_seed: Optional[int] = None,
    ) -> EngineResult[CombatRoundResult]:
        """Execute a single combat round with hit chance, evasion, critical rolls, and damage calculation."""
        if rng_seed is not None:
            random.seed(rng_seed)

        hit_chance = CombatCalculator.calculate_hit_chance(attacker, defender)
        hit_roll = random.random()

        if hit_roll > hit_chance:
            # Attack missed or was evaded
            is_evaded = hit_roll <= (hit_chance + defender.evasion)
            result = CombatRoundResult(
                attacker_name=attacker.name,
                defender_name=defender.name,
                is_hit=False,
                is_evaded=is_evaded,
                is_critical=False,
                damage_dealt=0,
                damage_type=attack_type,
                remaining_target_hp=target_hp,
            )
            return EngineResult.ok(data=result)

        # Hit connected - check for critical strike
        crit_roll = random.random()
        is_crit = crit_roll <= attacker.critical_chance

        if attack_type == "magical":
            damage = CombatCalculator.calculate_magical_damage(attacker, defender, is_crit)
        else:
            damage = CombatCalculator.calculate_physical_damage(attacker, defender, is_crit)

        new_hp = max(0, target_hp - damage)

        result = CombatRoundResult(
            attacker_name=attacker.name,
            defender_name=defender.name,
            is_hit=True,
            is_evaded=False,
            is_critical=is_crit,
            damage_dealt=damage,
            damage_type=attack_type,
            remaining_target_hp=new_hp,
        )

        return EngineResult.ok(data=result)
