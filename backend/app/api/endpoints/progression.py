"""FastAPI endpoints for Hunter Progression pipeline and live derived stats."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import RequireRole, get_current_user, get_db
from app.core.exceptions import AppException
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.stat_calculation_engine import CalculatedStats, StatCalculationEngine
from app.models.user import User, UserRole
from app.repositories.equipment_repository import SQLAlchemyEquipmentRepository
from app.repositories.hunter_attribute_repository import (
    SQLAlchemyHunterAttributeRepository,
)
from app.repositories.title_repository import SQLAlchemyTitleRepository
from app.services.equipment_service import EquipmentQueryService
from app.services.progression_service import ProgressionService

router = APIRouter()


class ProcessProgressionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    xp_gained: int = Field(..., ge=0, le=1_000_000)
    gold_gained: int = Field(default=0, ge=0, le=1_000_000)
    source: str = Field(default="admin_grant", min_length=1, max_length=100)


@router.post("/process", status_code=status.HTTP_200_OK)
def process_progression_event(
    request: ProcessProgressionRequest,
    current_user: User = Depends(RequireRole([UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    """Admin-only endpoint to process XP/Gold grants. Ordinary players cannot self-grant progression rewards."""
    uow = SQLAlchemyUnitOfWork(db)
    service = ProgressionService()
    try:
        payload = service.process_progression_reward(
            uow=uow,
            user_id=current_user.id,
            xp_gained=request.xp_gained,
            gold_gained=request.gold_gained,
            source=request.source,
        )
        return payload
    except AppException as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/stats", response_model=CalculatedStats)
def get_live_calculated_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CalculatedStats:
    """Retrieve live calculated combat stats for the authenticated hunter."""
    uow = SQLAlchemyUnitOfWork(db)
    attr_repo = SQLAlchemyHunterAttributeRepository()
    title_repo = SQLAlchemyTitleRepository()
    equipment_query = EquipmentQueryService(equipment_repository=SQLAlchemyEquipmentRepository())
    stat_engine = StatCalculationEngine()

    with uow:
        # Attributes (exclude cached equipment_bonus to prevent double counting)
        records = attr_repo.list_attributes_for_user(uow, current_user.id)
        attr_map = {
            rec.attribute_type: int(rec.base_value) + int(rec.bonus_value or 0)
            for rec in records
        }
        buff_bonuses: dict[str, int] = {}
        for rec in records:
            if rec.buff_bonus:
                key = rec.attribute_type.value.lower()
                buff_bonuses[key] = buff_bonuses.get(key, 0) + int(rec.buff_bonus)

        # Authoritative equipment bonuses (enchant, durability, ownership, deduped affixes)
        eq_bonuses, _ = equipment_query.resolve_effective_combat_bonuses(uow, current_user.id)

        # Title
        active_title_assoc = title_repo.get_active_title(uow, current_user.id)
        title_bonuses = {}
        if active_title_assoc and active_title_assoc.title:
            raw_b = active_title_assoc.title.passive_stat_bonuses or {}
            title_bonuses = {k.lower(): int(v) for k, v in raw_b.items() if isinstance(v, (int, float))}

        result = stat_engine.calculate_stats(
            attributes=attr_map,
            equipment_bonuses=eq_bonuses,
            title_bonuses=title_bonuses,
            buff_bonuses=buff_bonuses,
        )

        if not result.success or not result.data:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Stat calculation failed.")

        return result.data
