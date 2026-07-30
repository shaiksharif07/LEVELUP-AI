"""FastAPI endpoints for Hunter Attributes, Skills, Titles, and Achievements."""

from fastapi import APIRouter, Depends, HTTPException, status

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.user import User
from app.repositories.achievement_repository import SQLAlchemyAchievementRepository
from app.repositories.hunter_attribute_repository import SQLAlchemyHunterAttributeRepository
from app.repositories.skill_repository import SQLAlchemySkillRepository
from app.repositories.title_repository import SQLAlchemyTitleRepository
from app.schemas.hunter import AllocateAttributePointsRequest, HunterAttributesResponse
from app.services.achievement_service import AchievementService
from app.services.hunter_attribute_service import HunterAttributeService
from app.services.skill_service import SkillService
from app.services.title_service import TitleService

router = APIRouter()


class SkillUpgradeRequest(BaseModel):
    skill_id: str


class TitleEquipRequest(BaseModel):
    title_id: str


@router.get("/attributes", response_model=HunterAttributesResponse)
def get_attributes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> HunterAttributesResponse:
    """Retrieve hunter attributes and available unallocated stat points."""
    uow = SQLAlchemyUnitOfWork(db)
    service = HunterAttributeService(attribute_repository=SQLAlchemyHunterAttributeRepository())
    return service.get_hunter_attributes(uow, current_user.id)


@router.post("/attributes/allocate", response_model=HunterAttributesResponse)
def allocate_attributes(
    request: AllocateAttributePointsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> HunterAttributesResponse:
    """Allocate available stat points to hunter attributes."""
    uow = SQLAlchemyUnitOfWork(db)
    service = HunterAttributeService(attribute_repository=SQLAlchemyHunterAttributeRepository())
    try:
        return service.allocate_attribute_points(uow, current_user.id, request)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/skills/upgrade")
def upgrade_skill(
    request: SkillUpgradeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Unlock or upgrade a hunter skill."""
    uow = SQLAlchemyUnitOfWork(db)
    service = SkillService(skill_repository=SQLAlchemySkillRepository())
    try:
        import uuid
        skill_uuid = uuid.UUID(request.skill_id)
        hunter_skill = service.unlock_or_upgrade_skill(uow, current_user.id, skill_uuid)
        return {"message": "Skill upgraded successfully.", "skill_id": str(hunter_skill.skill_id), "new_level": hunter_skill.current_level}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/titles/equip")
def equip_title(
    request: TitleEquipRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Equip an active title."""
    uow = SQLAlchemyUnitOfWork(db)
    service = TitleService(title_repository=SQLAlchemyTitleRepository())
    try:
        import uuid
        title_uuid = uuid.UUID(request.title_id)
        assoc = service.equip_title(uow, current_user.id, title_uuid)
        return {"message": "Title equipped successfully.", "title_id": str(assoc.title_id)}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/achievements")
def get_achievements(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List achievements and progress for the current hunter."""
    uow = SQLAlchemyUnitOfWork(db)
    service = AchievementService(achievement_repository=SQLAlchemyAchievementRepository())
    achievements = service.list_user_achievements(uow, current_user.id)
    return [
        {
            "achievement_id": str(a.achievement_id),
            "progress": a.current_progress,
            "is_completed": a.is_completed,
            "completed_at": a.completed_at,
        }
        for a in achievements
    ]
