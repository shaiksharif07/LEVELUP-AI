"""Repository for managing Hunter Attribute records."""

import uuid
from abc import ABC, abstractmethod
from typing import List, Optional

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.hunter import AttributeType, HunterAttributeModel


class HunterAttributeRepository(ABC):
    """Abstract interface for Hunter Attribute persistence."""

    @abstractmethod
    def get_attribute(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, attribute_type: AttributeType
    ) -> Optional[HunterAttributeModel]:
        pass

    @abstractmethod
    def list_attributes_for_user(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterAttributeModel]:
        pass

    @abstractmethod
    def save_attribute(
        self, uow: AbstractUnitOfWork, attribute: HunterAttributeModel
    ) -> HunterAttributeModel:
        pass

    @abstractmethod
    def initialize_default_attributes(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterAttributeModel]:
        pass


class SQLAlchemyHunterAttributeRepository(HunterAttributeRepository):
    """SQLAlchemy implementation of HunterAttributeRepository."""

    def get_attribute(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, attribute_type: AttributeType
    ) -> Optional[HunterAttributeModel]:
        stmt = select(HunterAttributeModel).where(
            HunterAttributeModel.user_id == user_id,
            HunterAttributeModel.attribute_type == attribute_type,
        )
        return uow.db.execute(stmt).scalars().first()

    def list_attributes_for_user(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterAttributeModel]:
        stmt = select(HunterAttributeModel).where(HunterAttributeModel.user_id == user_id)
        records = list(uow.db.execute(stmt).scalars().all())
        if not records:
            records = self.initialize_default_attributes(uow, user_id)
        return records

    def save_attribute(
        self, uow: AbstractUnitOfWork, attribute: HunterAttributeModel
    ) -> HunterAttributeModel:
        uow.db.add(attribute)
        uow.db.flush()
        return attribute

    def initialize_default_attributes(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> List[HunterAttributeModel]:
        created: List[HunterAttributeModel] = []
        for attr_enum in AttributeType:
            record = HunterAttributeModel(
                user_id=user_id,
                attribute_type=attr_enum,
                base_value=10,
                bonus_value=0,
                equipment_bonus=0,
                buff_bonus=0,
            )
            uow.db.add(record)
            created.append(record)
        uow.db.flush()
        return created
