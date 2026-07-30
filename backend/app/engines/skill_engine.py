"""Pure domain engine managing skill execution, cooldowns, and upgrade validation."""

from dataclasses import dataclass
from typing import Any, Dict, Optional

from app.core.shared.results.engine_result import EngineResult
from app.models.skill import HunterSkill, Skill, SkillType


@dataclass
class SkillExecutionPayload:
    skill_name: str
    skill_type: SkillType
    mana_cost: int
    cooldown_seconds: int
    damage_multiplier: float
    buff_effect: Optional[Dict[str, Any]]


class SkillEngine:
    """Pure domain engine managing skill upgrade rules and execution scaling."""

    def upgrade_skill(
        self,
        hunter_skill: Optional[HunterSkill],
        skill_template: Skill,
        hunter_level: int,
        available_skill_points: int,
    ) -> EngineResult[int]:
        """Validate whether a skill can be unlocked or upgraded to the next level."""
        if hunter_level < skill_template.required_level:
            return EngineResult.fail(
                error=f"Hunter level {hunter_level} does not meet required level {skill_template.required_level}.",
                code="INSUFFICIENT_LEVEL",
            )

        if available_skill_points < 1:
            return EngineResult.fail(
                error="Insufficient skill points available.",
                code="INSUFFICIENT_SKILL_POINTS",
            )

        current_lvl = hunter_skill.current_level if hunter_skill else 0
        if current_lvl >= skill_template.max_level:
            return EngineResult.fail(
                error=f"Skill '{skill_template.name}' has already reached maximum level {skill_template.max_level}.",
                code="MAX_SKILL_LEVEL_REACHED",
            )

        next_level = current_lvl + 1
        return EngineResult.ok(data=next_level)

    def execute_skill(
        self,
        hunter_skill: HunterSkill,
        skill_template: Skill,
        current_mp: int,
    ) -> EngineResult[SkillExecutionPayload]:
        """Calculate scaled damage/buff multipliers and validate mana requirement."""
        if current_mp < skill_template.mana_cost:
            return EngineResult.fail(
                error=f"Insufficient MP ({current_mp}) for skill cost {skill_template.mana_cost}.",
                code="INSUFFICIENT_MANA",
            )

        scaling = skill_template.scaling or {}
        base_multiplier = float(scaling.get("base_multiplier", 1.5))
        per_level_growth = float(scaling.get("per_level_growth", 0.2))

        effective_multiplier = base_multiplier + (hunter_skill.current_level - 1) * per_level_growth

        payload = SkillExecutionPayload(
            skill_name=skill_template.name,
            skill_type=skill_template.skill_type,
            mana_cost=skill_template.mana_cost,
            cooldown_seconds=skill_template.cooldown_seconds,
            damage_multiplier=round(effective_multiplier, 2),
            buff_effect=scaling.get("buff_effect"),
        )

        return EngineResult.ok(data=payload)
