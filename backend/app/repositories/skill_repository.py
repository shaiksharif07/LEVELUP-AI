"""Repository for querying and persisting Skills and HunterSkill associations."""

import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.skill import HunterSkill, Skill


class SkillRepository(ABC):
    """Abstract interface for Skill persistence."""

    @abstractmethod
    def get_skill_by_id(
        self, uow: AbstractUnitOfWork, skill_id: uuid.UUID
    ) -> Optional[Skill]:
        pass

    @abstractmethod
    def get_skill_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[Skill]:
        pass

    @abstractmethod
    def get_hunter_skill(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, skill_id: uuid.UUID
    ) -> Optional[HunterSkill]:
        pass

    @abstractmethod
    def list_user_skills(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterSkill]:
        pass

    @abstractmethod
    def list_all_skills(self, uow: AbstractUnitOfWork) -> List[Skill]:
        pass

    @abstractmethod
    def save_hunter_skill(
        self, uow: AbstractUnitOfWork, hunter_skill: HunterSkill
    ) -> HunterSkill:
        pass


class SQLAlchemySkillRepository(SkillRepository):
    """SQLAlchemy implementation of SkillRepository."""

    def get_skill_by_id(
        self, uow: AbstractUnitOfWork, skill_id: uuid.UUID
    ) -> Optional[Skill]:
        return uow.db.get(Skill, skill_id)

    def get_skill_by_name(
        self, uow: AbstractUnitOfWork, name: str
    ) -> Optional[Skill]:
        stmt = select(Skill).where(Skill.name == name)
        return uow.db.execute(stmt).scalars().first()

    def get_hunter_skill(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, skill_id: uuid.UUID
    ) -> Optional[HunterSkill]:
        stmt = select(HunterSkill).where(
            HunterSkill.user_id == user_id,
            HunterSkill.skill_id == skill_id,
        )
        return uow.db.execute(stmt).scalars().first()

    def list_user_skills(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterSkill]:
        stmt = select(HunterSkill).where(HunterSkill.user_id == user_id)
        return list(uow.db.execute(stmt).scalars().all())

    def list_all_skills(self, uow: AbstractUnitOfWork) -> List[Skill]:
        stmt = select(Skill)
        return list(uow.db.execute(stmt).scalars().all())

    def save_hunter_skill(
        self, uow: AbstractUnitOfWork, hunter_skill: HunterSkill
    ) -> HunterSkill:
        uow.db.add(hunter_skill)
        uow.db.flush()
        return hunter_skill
