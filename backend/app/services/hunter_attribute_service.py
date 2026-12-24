"""Service managing Hunter Attribute allocation and queries."""

import logging
import uuid

from sqlalchemy import select

from app.core.unit_of_work import AbstractUnitOfWork
from app.models.user import Profile
from app.repositories.hunter_attribute_repository import HunterAttributeRepository
from app.schemas.hunter import (
    AllocateAttributePointsRequest,
    AttributeDetailSchema,
    HunterAttributesResponse,
)

logger = logging.getLogger(__name__)


class HunterAttributeService:
    """Service handling stat point allocations and attribute detailed queries."""

    def __init__(self, attribute_repository: HunterAttributeRepository) -> None:
        self.attribute_repository = attribute_repository

    def allocate_attribute_points(
        self,
        uow: AbstractUnitOfWork,
        user_id: uuid.UUID,
        request: AllocateAttributePointsRequest,
    ) -> HunterAttributesResponse:
        """Allocate available stat points across Strength, Agility, Vitality, Intelligence, Perception, Luck."""
        with uow:
            stmt = select(Profile).where(Profile.user_id == user_id)
            bind = uow.db.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
            profile = uow.db.execute(stmt).scalars().first()
            if not profile:
                raise ValueError("Hunter profile not found.")

            for attr_type, points in request.allocations.items():
                if points < 0:
                    raise ValueError(
                        f"Allocation for '{attr_type.value}' cannot be negative."
                    )

            total_requested = sum(request.allocations.values())
            if total_requested <= 0:
                raise ValueError("Must allocate at least 1 attribute point.")

            if profile.stat_points < total_requested:
                raise ValueError(
                    f"Insufficient stat points. Available: {profile.stat_points}, Requested: {total_requested}."
                )

            # Deduct points from profile pool
            profile.stat_points -= total_requested
            uow.db.add(profile)

            # Ensure default attribute records are initialized
            records_map = {
                r.attribute_type: r
                for r in self.attribute_repository.list_attributes_for_user(uow, user_id)
            }

            # Apply points to each attribute record
            for attr_type, points in request.allocations.items():
                if points <= 0:
                    continue

                record = records_map.get(attr_type)
                if not record:
                    raise ValueError(f"Attribute record for '{attr_type.value}' not found.")

                record.bonus_value += points
                self.attribute_repository.save_attribute(uow, record)

            records = list(records_map.values())

            details = [AttributeDetailSchema.model_validate(r) for r in records]

            logger.info(f"Hunter {user_id} allocated {total_requested} stat points.")
            return HunterAttributesResponse(
                user_id=user_id,
                unallocated_stat_points=profile.stat_points,
                attributes=details,
            )

    def get_hunter_attributes(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID
    ) -> HunterAttributesResponse:
        """Retrieve current hunter attribute totals."""
        with uow:
            profile = uow.db.get(Profile, user_id)
            unallocated = profile.stat_points if profile else 0
            records = self.attribute_repository.list_attributes_for_user(uow, user_id)
            details = [AttributeDetailSchema.model_validate(r) for r in records]

            return HunterAttributesResponse(
                user_id=user_id,
                unallocated_stat_points=unallocated,
                attributes=details,
            )

