"""Service managing skill unlocks, upgrades, and executions."""

import logging
import uuid
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.skill_engine import SkillEngine, SkillExecutionPayload
from app.models.skill import HunterSkill
from app.models.user import Profile
from app.repositories.skill_repository import SkillRepository

logger = logging.getLogger(__name__)


class SkillService:
    """Service handling hunter skill operations."""

    def __init__(
        self,
        skill_repository: SkillRepository,
        skill_engine: Optional[SkillEngine] = None,
    ) -> None:
        self.skill_repository = skill_repository
        self.engine = skill_engine or SkillEngine()

    def unlock_or_upgrade_skill(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        skill_id: uuid.UUID,
    ) -> HunterSkill:
        """Unlock a new skill or upgrade an existing skill level."""
        with uow:
            stmt = select(Profile).where(Profile.user_id == user_id)
            bind = uow.db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
            profile = uow.db.execute(stmt).scalars().first()
            if not profile:
                raise ValueError("Hunter profile not found.")

            skill_template = self.skill_repository.get_skill_by_id(uow, skill_id)
            if not skill_template:
                raise ValueError("Skill template not found.")

            hunter_skill = self.skill_repository.get_hunter_skill(uow, user_id, skill_id)

            result = self.engine.upgrade_skill(
                hunter_skill=hunter_skill,
                skill_template=skill_template,
                hunter_level=profile.level,
                available_skill_points=profile.skill_points,
            )

            if not result.success or result.data is None:
                raise ValueError(result.primary_error or "Skill upgrade failed.")

            new_level = result.data
            profile.skill_points -= 1
            uow.db.add(profile)

            if hunter_skill:
                hunter_skill.current_level = new_level
            else:
                hunter_skill = HunterSkill(
                    user_id=user_id,
                    skill_id=skill_id,
                    current_level=new_level,
                    is_equipped=True,
                )

            saved = self.skill_repository.save_hunter_skill(uow, hunter_skill)
            logger.info(f"Hunter {user_id} upgraded skill '{skill_template.name}' to level {new_level}.")
            return saved

    def execute_skill(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        skill_id: uuid.UUID,
        current_mp: int,
    ) -> SkillExecutionPayload:
        """Execute a hunter skill and calculate output damage/effect payload."""
        with uow:
            skill_template = self.skill_repository.get_skill_by_id(uow, skill_id)
            if not skill_template:
                raise ValueError("Skill template not found.")

            hunter_skill = self.skill_repository.get_hunter_skill(uow, user_id, skill_id)
            if not hunter_skill:
                raise ValueError("Hunter has not unlocked this skill.")

            result = self.engine.execute_skill(
                hunter_skill=hunter_skill,
                skill_template=skill_template,
                current_mp=current_mp,
            )

            if not result.success or not result.data:
                raise ValueError(result.primary_error or "Skill execution failed.")

            return result.data

    def list_user_skills(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterSkill]:
        """List all unlocked skills owned by a hunter."""
        with uow:
            return self.skill_repository.list_user_skills(uow, user_id)
