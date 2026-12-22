"""Pydantic v2 validation schemas for Hunter Attributes and Profile response."""

import uuid
from typing import Dict, List

from pydantic import BaseModel, ConfigDict, Field

from app.models.hunter import AttributeType


class AttributeDetailSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    attribute_type: AttributeType
    base_value: int
    bonus_value: int
    equipment_bonus: int
    buff_bonus: int
    final_value: int


class AllocateAttributePointsRequest(BaseModel):
    allocations: Dict[AttributeType, int] = Field(
        ..., description="Map of AttributeType to number of stat points allocated"
    )


class HunterAttributesResponse(BaseModel):
    user_id: uuid.UUID
    unallocated_stat_points: int
    attributes: List[AttributeDetailSchema]
