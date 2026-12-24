"""Pure domain engine for Combat Status Effects, Buffs & Debuffs (Sprint 8 Module 3)."""

import random
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from app.engines.combat_engine import CombatParticipant

# Hard server-side safety bounds
MAX_DURATION_TURNS = 20
MAX_STACKS = 5
MAX_PCT_MAGNITUDE = 0.80
MAX_FLAT_MAGNITUDE = 10_000.0
MAX_DAMAGE_REDUCTION_PCT = 0.75
MIN_COMBAT_STAT = 1
MIN_RATE = 0.01
MAX_ACCURACY = 0.999
MAX_EVASION = 0.75
MAX_CRIT_CHANCE = 0.95


class StatusEffectType(str, Enum):
    # Offensive / Damage-over-Time
    POISON = "POISON"
    BURN = "BURN"
    BLEED = "BLEED"
    # Defensive
    DEFENSE_UP = "DEFENSE_UP"
    DAMAGE_REDUCTION = "DAMAGE_REDUCTION"
    SHIELD = "SHIELD"
    # Control (Crowd Control)
    STUN = "STUN"
    FREEZE = "FREEZE"
    SILENCE = "SILENCE"
    # Positive Buffs
    ATTACK_UP = "ATTACK_UP"
    CRIT_CHANCE_UP = "CRIT_CHANCE_UP"
    REGEN = "REGEN"
    # Negative Debuffs
    ATTACK_DOWN = "ATTACK_DOWN"
    DEFENSE_DOWN = "DEFENSE_DOWN"
    ACCURACY_DOWN = "ACCURACY_DOWN"
    EVASION_DOWN = "EVASION_DOWN"


class StatusEffectCategory(str, Enum):
    OFFENSIVE = "OFFENSIVE"
    DEFENSIVE = "DEFENSIVE"
    CONTROL = "CONTROL"
    POSITIVE = "POSITIVE"
    NEGATIVE = "NEGATIVE"


class StatusEffectSource(str, Enum):
    SKILL = "SKILL"
    ENEMY = "ENEMY"
    ENVIRONMENT = "ENVIRONMENT"
    SYSTEM = "SYSTEM"


class StatusEffectTarget(str, Enum):
    PLAYER = "PLAYER"
    ENEMY = "ENEMY"


class StackPolicy(str, Enum):
    UNIQUE = "UNIQUE"
    REFRESH = "REFRESH"
    STACK = "STACK"
    REPLACE = "REPLACE"
    HIGHEST_VALUE = "HIGHEST_VALUE"


@dataclass(frozen=True)
class EffectMetadata:
    category: StatusEffectCategory
    default_stack_policy: StackPolicy
    default_max_stacks: int = 1
    is_dot: bool = False
    is_hot: bool = False
    is_cc: bool = False
    blocks_action: bool = False
    blocks_skills: bool = False
    is_harmful: bool = False


EFFECT_METADATA: Dict[StatusEffectType, EffectMetadata] = {
    StatusEffectType.POISON: EffectMetadata(
        category=StatusEffectCategory.OFFENSIVE,
        default_stack_policy=StackPolicy.STACK,
        default_max_stacks=3,
        is_dot=True,
        is_harmful=True,
    ),
    StatusEffectType.BURN: EffectMetadata(
        category=StatusEffectCategory.OFFENSIVE,
        default_stack_policy=StackPolicy.REFRESH,
        default_max_stacks=3,
        is_dot=True,
        is_harmful=True,
    ),
    StatusEffectType.BLEED: EffectMetadata(
        category=StatusEffectCategory.OFFENSIVE,
        default_stack_policy=StackPolicy.STACK,
        default_max_stacks=3,
        is_dot=True,
        is_harmful=True,
    ),
    StatusEffectType.DEFENSE_UP: EffectMetadata(
        category=StatusEffectCategory.DEFENSIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
    ),
    StatusEffectType.DAMAGE_REDUCTION: EffectMetadata(
        category=StatusEffectCategory.DEFENSIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
    ),
    StatusEffectType.SHIELD: EffectMetadata(
        category=StatusEffectCategory.DEFENSIVE,
        default_stack_policy=StackPolicy.REPLACE,
    ),
    StatusEffectType.STUN: EffectMetadata(
        category=StatusEffectCategory.CONTROL,
        default_stack_policy=StackPolicy.UNIQUE,
        is_cc=True,
        blocks_action=True,
        is_harmful=True,
    ),
    StatusEffectType.FREEZE: EffectMetadata(
        category=StatusEffectCategory.CONTROL,
        default_stack_policy=StackPolicy.UNIQUE,
        is_cc=True,
        blocks_action=True,
        is_harmful=True,
    ),
    StatusEffectType.SILENCE: EffectMetadata(
        category=StatusEffectCategory.CONTROL,
        default_stack_policy=StackPolicy.REFRESH,
        is_cc=True,
        blocks_skills=True,
        is_harmful=True,
    ),
    StatusEffectType.ATTACK_UP: EffectMetadata(
        category=StatusEffectCategory.POSITIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
    ),
    StatusEffectType.CRIT_CHANCE_UP: EffectMetadata(
        category=StatusEffectCategory.POSITIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
    ),
    StatusEffectType.REGEN: EffectMetadata(
        category=StatusEffectCategory.POSITIVE,
        default_stack_policy=StackPolicy.REFRESH,
        is_hot=True,
    ),
    StatusEffectType.ATTACK_DOWN: EffectMetadata(
        category=StatusEffectCategory.NEGATIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
        is_harmful=True,
    ),
    StatusEffectType.DEFENSE_DOWN: EffectMetadata(
        category=StatusEffectCategory.NEGATIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
        is_harmful=True,
    ),
    StatusEffectType.ACCURACY_DOWN: EffectMetadata(
        category=StatusEffectCategory.NEGATIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
        is_harmful=True,
    ),
    StatusEffectType.EVASION_DOWN: EffectMetadata(
        category=StatusEffectCategory.NEGATIVE,
        default_stack_policy=StackPolicy.HIGHEST_VALUE,
        is_harmful=True,
    ),
}


@dataclass(frozen=True)
class StatusEffectSpec:
    """Authoritative server-side blueprint describing an effect to apply."""

    effect_type: StatusEffectType
    duration_turns: int
    magnitude: float = 0.0
    is_percentage: bool = False
    chance: float = 1.0
    source: StatusEffectSource = StatusEffectSource.SKILL
    source_id: Optional[str] = None
    target: StatusEffectTarget = StatusEffectTarget.ENEMY
    stack_policy: Optional[StackPolicy] = None
    max_stacks: Optional[int] = None


@dataclass
class ActiveStatusEffect:
    """Runtime representation of a live status effect bound to an encounter target."""

    id: uuid.UUID
    effect_type: StatusEffectType
    category: StatusEffectCategory
    source: StatusEffectSource
    target: StatusEffectTarget
    magnitude: float
    is_percentage: bool
    remaining_turns: int
    max_duration: int
    stacks: int = 1
    max_stacks: int = 1
    stack_policy: StackPolicy = StackPolicy.REFRESH
    source_id: Optional[str] = None
    shield_remaining: int = 0
    applied_turn: int = 0
    last_tick_turn: Optional[int] = None


@dataclass
class StatusApplicationResult:
    outcome: str  # applied | refreshed | stacked | replaced | resisted | ignored | invalid
    effect: Optional[ActiveStatusEffect] = None
    reason: Optional[str] = None


@dataclass
class StatusTriggerEvent:
    effect_id: uuid.UUID
    effect_type: StatusEffectType
    target: StatusEffectTarget
    kind: str  # dot | hot | cc_block | cc_silence
    amount: int = 0
    stacks: int = 1


@dataclass
class StatusTickResult:
    target: StatusEffectTarget
    dot_damage: int = 0
    hot_healing: int = 0
    new_hp: int = 0
    is_action_blocked: bool = False
    is_skill_blocked: bool = False
    triggers: List[StatusTriggerEvent] = field(default_factory=list)


@dataclass
class EffectiveCombatStats:
    participant: CombatParticipant
    damage_reduction_pct: float = 0.0
    shield_pool: int = 0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class StatusEffectEngine:
    """Pure, deterministic domain engine for status effect validation, stacking, ticking, and modifiers."""

    @staticmethod
    def validate_spec(spec: StatusEffectSpec) -> Tuple[bool, Optional[str]]:
        if not isinstance(spec.effect_type, StatusEffectType):
            return False, "Unsupported status effect type."
        if spec.duration_turns < 1 or spec.duration_turns > MAX_DURATION_TURNS:
            return (
                False,
                f"Effect duration must be between 1 and {MAX_DURATION_TURNS} turns.",
            )
        if spec.chance < 0.0 or spec.chance > 1.0:
            return False, "Effect chance must be between 0.0 and 1.0."
        if spec.magnitude < 0.0:
            return False, "Effect magnitude cannot be negative."
        max_mag = MAX_PCT_MAGNITUDE if spec.is_percentage else MAX_FLAT_MAGNITUDE
        if spec.magnitude > max_mag:
            return (
                False,
                f"Effect magnitude exceeds maximum allowed bound ({max_mag}).",
            )
        meta = EFFECT_METADATA[spec.effect_type]
        eff_max_stacks = spec.max_stacks if spec.max_stacks is not None else meta.default_max_stacks
        if eff_max_stacks < 1 or eff_max_stacks > MAX_STACKS:
            return False, f"max_stacks must be between 1 and {MAX_STACKS}."
        return True, None

    @staticmethod
    def parse_spec_dict(
        raw: Dict[str, Any],
        *,
        default_source: StatusEffectSource,
        default_target: StatusEffectTarget,
        source_id: Optional[str] = None,
    ) -> Optional[StatusEffectSpec]:
        """Safely parse a server-side JSON spec from Skill.scaling or EnemyDefinition."""
        raw_type = raw.get("effect_type") or raw.get("type")
        if not raw_type:
            return None
        try:
            fx_type = StatusEffectType(str(raw_type).upper())
        except ValueError:
            return None

        raw_target = raw.get("target")
        try:
            target = (
                StatusEffectTarget(str(raw_target).upper())
                if raw_target
                else default_target
            )
        except ValueError:
            target = default_target

        raw_policy = raw.get("stack_policy")
        policy: Optional[StackPolicy] = None
        if raw_policy:
            try:
                policy = StackPolicy(str(raw_policy).upper())
            except ValueError:
                policy = None

        try:
            duration = int(raw.get("duration_turns", raw.get("duration", 1)))
            magnitude = float(raw.get("magnitude", raw.get("value", 0.0)))
            chance = float(raw.get("chance", 1.0))
            max_stacks_raw = raw.get("max_stacks")
            max_stacks = int(max_stacks_raw) if max_stacks_raw is not None else None
        except (TypeError, ValueError):
            return None

        return StatusEffectSpec(
            effect_type=fx_type,
            duration_turns=duration,
            magnitude=magnitude,
            is_percentage=bool(raw.get("is_percentage", False)),
            chance=chance,
            source=default_source,
            source_id=source_id,
            target=target,
            stack_policy=policy,
            max_stacks=max_stacks,
        )

    @classmethod
    def specs_from_skill_scaling(
        cls,
        scaling: Optional[Dict[str, Any]],
        *,
        source_id: str,
    ) -> List[StatusEffectSpec]:
        if not scaling or not isinstance(scaling, dict):
            return []
        specs: List[StatusEffectSpec] = []
        raw_list = scaling.get("status_effects")
        if isinstance(raw_list, list):
            for entry in raw_list:
                if isinstance(entry, dict):
                    parsed = cls.parse_spec_dict(
                        entry,
                        default_source=StatusEffectSource.SKILL,
                        default_target=StatusEffectTarget.ENEMY,
                        source_id=source_id,
                    )
                    if parsed is not None:
                        specs.append(parsed)
        buff_entry = scaling.get("buff_effect")
        if isinstance(buff_entry, dict) and buff_entry.get("effect_type"):
            parsed_buff = cls.parse_spec_dict(
                buff_entry,
                default_source=StatusEffectSource.SKILL,
                default_target=StatusEffectTarget.PLAYER,
                source_id=source_id,
            )
            if parsed_buff is not None:
                specs.append(parsed_buff)
        return specs

    @classmethod
    def specs_from_enemy_definitions(
        cls,
        raw_list: Optional[List[Dict[str, Any]]],
        *,
        source_id: str,
    ) -> List[StatusEffectSpec]:
        if not raw_list or not isinstance(raw_list, list):
            return []
        specs: List[StatusEffectSpec] = []
        for entry in raw_list:
            if isinstance(entry, dict):
                parsed = cls.parse_spec_dict(
                    entry,
                    default_source=StatusEffectSource.ENEMY,
                    default_target=StatusEffectTarget.PLAYER,
                    source_id=source_id,
                )
                if parsed is not None:
                    specs.append(parsed)
        return specs

    def apply_effect(
        self,
        active_effects: List[ActiveStatusEffect],
        spec: StatusEffectSpec,
        *,
        current_turn: int,
        immunities: Optional[Set[str]] = None,
        resistances: Optional[Dict[str, float]] = None,
        rng_seed: Optional[int] = None,
    ) -> Tuple[List[ActiveStatusEffect], StatusApplicationResult]:
        """Validate, roll chance/resistance, and apply stacking policy deterministically."""
        valid, err = self.validate_spec(spec)
        if not valid:
            return active_effects, StatusApplicationResult(outcome="invalid", reason=err)

        meta = EFFECT_METADATA[spec.effect_type]
        rng = random.Random(rng_seed)

        # Roll base application chance
        if spec.chance < 1.0 and rng.random() > spec.chance:
            return active_effects, StatusApplicationResult(
                outcome="ignored", reason="Effect application chance did not trigger."
            )

        # Check immunity and resistance for harmful effects only
        if meta.is_harmful:
            imm_set = {str(x).upper() for x in (immunities or set())}
            if (
                spec.effect_type.value in imm_set
                or meta.category.value in imm_set
            ):
                return active_effects, StatusApplicationResult(
                    outcome="resisted",
                    reason=f"Target is immune to {spec.effect_type.value}.",
                )

            if resistances:
                norm_res = {str(k).upper(): float(v) for k, v in resistances.items()}
                resist_pct = max(
                    norm_res.get(spec.effect_type.value, 0.0),
                    norm_res.get(meta.category.value, 0.0),
                )
                resist_pct = _clamp(resist_pct, 0.0, 1.0)
                if resist_pct > 0.0 and rng.random() < resist_pct:
                    return active_effects, StatusApplicationResult(
                        outcome="resisted",
                        reason=f"Target resisted {spec.effect_type.value}.",
                    )

        policy = spec.stack_policy or meta.default_stack_policy
        max_stacks = min(
            MAX_STACKS,
            max(1, spec.max_stacks if spec.max_stacks is not None else meta.default_max_stacks),
        )
        shield_value = (
            max(0, int(round(spec.magnitude)))
            if spec.effect_type == StatusEffectType.SHIELD
            else 0
        )

        # Search for existing active instance on same target with same effect_type
        existing = next(
            (
                fx
                for fx in active_effects
                if fx.target == spec.target
                and fx.effect_type == spec.effect_type
                and fx.remaining_turns > 0
            ),
            None,
        )

        if existing is not None:
            if policy == StackPolicy.UNIQUE:
                return active_effects, StatusApplicationResult(
                    outcome="ignored",
                    effect=existing,
                    reason=f"{spec.effect_type.value} is already active (UNIQUE).",
                )
            if policy == StackPolicy.REFRESH:
                existing.remaining_turns = max(existing.remaining_turns, spec.duration_turns)
                existing.max_duration = max(existing.max_duration, spec.duration_turns)
                existing.applied_turn = current_turn
                return active_effects, StatusApplicationResult(
                    outcome="refreshed", effect=existing
                )
            if policy == StackPolicy.STACK:
                if existing.stacks < max_stacks:
                    existing.stacks += 1
                existing.max_stacks = max_stacks
                existing.remaining_turns = max(existing.remaining_turns, spec.duration_turns)
                existing.max_duration = max(existing.max_duration, spec.duration_turns)
                existing.magnitude = max(existing.magnitude, spec.magnitude)
                existing.applied_turn = current_turn
                return active_effects, StatusApplicationResult(
                    outcome="stacked", effect=existing
                )
            if policy == StackPolicy.REPLACE:
                existing.magnitude = spec.magnitude
                existing.is_percentage = spec.is_percentage
                existing.remaining_turns = spec.duration_turns
                existing.max_duration = spec.duration_turns
                existing.source = spec.source
                existing.source_id = spec.source_id
                existing.shield_remaining = shield_value
                existing.applied_turn = current_turn
                existing.last_tick_turn = None
                return active_effects, StatusApplicationResult(
                    outcome="replaced", effect=existing
                )
            if policy == StackPolicy.HIGHEST_VALUE:
                if spec.magnitude > existing.magnitude:
                    existing.magnitude = spec.magnitude
                    existing.is_percentage = spec.is_percentage
                    existing.remaining_turns = spec.duration_turns
                    existing.max_duration = spec.duration_turns
                    existing.source = spec.source
                    existing.source_id = spec.source_id
                    existing.applied_turn = current_turn
                    return active_effects, StatusApplicationResult(
                        outcome="replaced", effect=existing
                    )
                if spec.magnitude == existing.magnitude:
                    existing.remaining_turns = max(
                        existing.remaining_turns, spec.duration_turns
                    )
                    existing.applied_turn = current_turn
                    return active_effects, StatusApplicationResult(
                        outcome="refreshed", effect=existing
                    )
                return active_effects, StatusApplicationResult(
                    outcome="ignored",
                    effect=existing,
                    reason="Existing effect has higher magnitude.",
                )

        new_fx = ActiveStatusEffect(
            id=uuid.uuid4(),
            effect_type=spec.effect_type,
            category=meta.category,
            source=spec.source,
            source_id=spec.source_id,
            target=spec.target,
            magnitude=spec.magnitude,
            is_percentage=spec.is_percentage,
            remaining_turns=spec.duration_turns,
            max_duration=spec.duration_turns,
            stacks=1,
            max_stacks=max_stacks,
            stack_policy=policy,
            shield_remaining=shield_value,
            applied_turn=current_turn,
            last_tick_turn=None,
        )
        active_effects.append(new_fx)
        return active_effects, StatusApplicationResult(outcome="applied", effect=new_fx)

    def process_start_of_turn(
        self,
        active_effects: Sequence[ActiveStatusEffect],
        *,
        target: StatusEffectTarget,
        current_hp: int,
        max_hp: int,
        current_turn: int,
    ) -> StatusTickResult:
        """Process DOT/HOT ticks and CC flags once per actor turn."""
        result = StatusTickResult(target=target, new_hp=current_hp)
        hp = current_hp

        for fx in active_effects:
            if fx.target != target or fx.remaining_turns <= 0:
                continue
            meta = EFFECT_METADATA[fx.effect_type]

            if meta.blocks_action:
                result.is_action_blocked = True
                result.triggers.append(
                    StatusTriggerEvent(
                        effect_id=fx.id,
                        effect_type=fx.effect_type,
                        target=target,
                        kind="cc_block",
                        stacks=fx.stacks,
                    )
                )
            if meta.blocks_skills:
                result.is_skill_blocked = True
                result.triggers.append(
                    StatusTriggerEvent(
                        effect_id=fx.id,
                        effect_type=fx.effect_type,
                        target=target,
                        kind="cc_silence",
                        stacks=fx.stacks,
                    )
                )

            # Prevent double-ticking the same effect within a single turn
            if fx.last_tick_turn == current_turn:
                continue

            if meta.is_dot:
                per_stack = (
                    max_hp * fx.magnitude if fx.is_percentage else fx.magnitude
                )
                dmg = max(1, int(round(per_stack * fx.stacks)))
                hp = max(0, hp - dmg)
                result.dot_damage += dmg
                fx.last_tick_turn = current_turn
                result.triggers.append(
                    StatusTriggerEvent(
                        effect_id=fx.id,
                        effect_type=fx.effect_type,
                        target=target,
                        kind="dot",
                        amount=dmg,
                        stacks=fx.stacks,
                    )
                )
            elif meta.is_hot:
                per_stack = (
                    max_hp * fx.magnitude if fx.is_percentage else fx.magnitude
                )
                heal = max(1, int(round(per_stack * fx.stacks)))
                actual_heal = max(0, min(max_hp, hp + heal) - hp)
                hp = min(max_hp, hp + heal)
                result.hot_healing += actual_heal
                fx.last_tick_turn = current_turn
                result.triggers.append(
                    StatusTriggerEvent(
                        effect_id=fx.id,
                        effect_type=fx.effect_type,
                        target=target,
                        kind="hot",
                        amount=actual_heal,
                        stacks=fx.stacks,
                    )
                )

        result.new_hp = hp
        return result

    def compute_modified_participant(
        self,
        base: CombatParticipant,
        active_effects: Sequence[ActiveStatusEffect],
        *,
        target: StatusEffectTarget,
    ) -> EffectiveCombatStats:
        """Apply temporary combat modifiers deterministically: base -> flat -> pct -> clamp."""
        atk_flat = 0.0
        atk_pct = 0.0
        def_flat = 0.0
        def_pct = 0.0
        crit_add = 0.0
        acc_add = 0.0
        eva_add = 0.0
        dmg_red_pct = 0.0
        shield_pool = 0

        for fx in active_effects:
            if fx.target != target or fx.remaining_turns <= 0:
                continue
            eff_val = fx.magnitude * fx.stacks

            if fx.effect_type == StatusEffectType.ATTACK_UP:
                if fx.is_percentage:
                    atk_pct += eff_val
                else:
                    atk_flat += eff_val
            elif fx.effect_type == StatusEffectType.ATTACK_DOWN:
                if fx.is_percentage:
                    atk_pct -= eff_val
                else:
                    atk_flat -= eff_val
            elif fx.effect_type == StatusEffectType.DEFENSE_UP:
                if fx.is_percentage:
                    def_pct += eff_val
                else:
                    def_flat += eff_val
            elif fx.effect_type == StatusEffectType.DEFENSE_DOWN:
                if fx.is_percentage:
                    def_pct -= eff_val
                else:
                    def_flat -= eff_val
            elif fx.effect_type == StatusEffectType.CRIT_CHANCE_UP:
                crit_add += eff_val
            elif fx.effect_type == StatusEffectType.ACCURACY_DOWN:
                acc_add -= eff_val
            elif fx.effect_type == StatusEffectType.EVASION_DOWN:
                eva_add -= eff_val
            elif fx.effect_type == StatusEffectType.DAMAGE_REDUCTION:
                dmg_red_pct += eff_val
            elif fx.effect_type == StatusEffectType.SHIELD:
                shield_pool += max(0, int(fx.shield_remaining))

        attack_power = max(
            MIN_COMBAT_STAT,
            int(round((base.attack_power + atk_flat) * max(0.2, 1.0 + atk_pct))),
        )
        magic_power = max(
            MIN_COMBAT_STAT,
            int(round((base.magic_power + atk_flat) * max(0.2, 1.0 + atk_pct))),
        )
        defense = max(
            0,
            int(round((base.defense + def_flat) * max(0.2, 1.0 + def_pct))),
        )
        magic_defense = max(
            0,
            int(round((base.magic_defense + def_flat) * max(0.2, 1.0 + def_pct))),
        )
        critical_chance = round(
            _clamp(base.critical_chance + crit_add, 0.0, MAX_CRIT_CHANCE), 4
        )
        accuracy = round(_clamp(base.accuracy + acc_add, MIN_RATE, MAX_ACCURACY), 4)
        evasion = round(_clamp(base.evasion + eva_add, 0.0, MAX_EVASION), 4)
        damage_reduction_pct = round(
            _clamp(dmg_red_pct, 0.0, MAX_DAMAGE_REDUCTION_PCT), 4
        )

        modified = CombatParticipant(
            name=base.name,
            attack_power=attack_power,
            magic_power=magic_power,
            defense=defense,
            magic_defense=magic_defense,
            accuracy=accuracy,
            evasion=evasion,
            critical_chance=critical_chance,
            critical_damage=base.critical_damage,
        )
        return EffectiveCombatStats(
            participant=modified,
            damage_reduction_pct=damage_reduction_pct,
            shield_pool=shield_pool,
        )

    @staticmethod
    def absorb_shield(
        active_effects: List[ActiveStatusEffect],
        *,
        target: StatusEffectTarget,
        incoming_damage: int,
    ) -> Tuple[List[ActiveStatusEffect], int, int]:
        """Absorb incoming damage with active SHIELD effects (FIFO). Returns (effects, net_dmg, absorbed)."""
        if incoming_damage <= 0:
            return active_effects, 0, 0
        remaining_dmg = incoming_damage
        absorbed = 0
        kept: List[ActiveStatusEffect] = []

        for fx in active_effects:
            if (
                fx.target == target
                and fx.effect_type == StatusEffectType.SHIELD
                and fx.shield_remaining > 0
                and remaining_dmg > 0
            ):
                taken = min(fx.shield_remaining, remaining_dmg)
                fx.shield_remaining -= taken
                remaining_dmg -= taken
                absorbed += taken
                if fx.shield_remaining <= 0:
                    continue
            kept.append(fx)
        return kept, remaining_dmg, absorbed

    @staticmethod
    def decrement_and_expire(
        active_effects: List[ActiveStatusEffect],
        *,
        target: StatusEffectTarget,
        current_turn: int,
    ) -> Tuple[List[ActiveStatusEffect], List[ActiveStatusEffect]]:
        """Decrement remaining_turns once for effects applied before current_turn; remove expired."""
        kept: List[ActiveStatusEffect] = []
        expired: List[ActiveStatusEffect] = []
        for fx in active_effects:
            if fx.target == target and fx.applied_turn < current_turn:
                fx.remaining_turns -= 1
            if fx.remaining_turns <= 0:
                expired.append(fx)
            else:
                kept.append(fx)
        return kept, expired
