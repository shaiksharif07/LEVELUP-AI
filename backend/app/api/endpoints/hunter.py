"""FastAPI endpoints for Hunter Attributes, Skills, Titles, and Achievements."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.models.hunter import AttributeType
from app.models.user import User
from app.repositories.hunter_attribute_repository import (
    SQLAlchemyHunterAttributeRepository,
)
from app.repositories.skill_repository import SQLAlchemySkillRepository
from app.repositories.title_repository import SQLAlchemyTitleRepository
from app.schemas.hunter import AllocateAttributePointsRequest, HunterAttributesResponse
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


@router.post("/attributes/spend")
def spend_attributes_legacy(
    allocations: dict,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Legacy endpoint spending attribute points across hunter stats."""
    uow = SQLAlchemyUnitOfWork(db)
    service = HunterAttributeService(attribute_repository=SQLAlchemyHunterAttributeRepository())

    formatted_allocs = {}
    for stat_name, val in allocations.items():
        if isinstance(val, int) and val > 0:
            try:
                formatted_allocs[AttributeType(stat_name.lower())] = val
            except ValueError:
                pass

    req = AllocateAttributePointsRequest(allocations=formatted_allocs)
    try:
        service.allocate_attribute_points(uow, current_user.id, req)

        # Sync legacy HunterAttribute rows if present
        from sqlalchemy import select

        from app.models.user import HunterAttribute
        for stat_enum, points in formatted_allocs.items():
            stmt = select(HunterAttribute).where(
                HunterAttribute.profile_id == current_user.id,
                HunterAttribute.name == stat_enum.value,
            )
            legacy_attr = db.execute(stmt).scalars().first()
            if legacy_attr:
                legacy_attr.current_value += points
                db.add(legacy_attr)
        db.flush()
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    from app.engines.power_engine import calculate_power_score
    new_power = calculate_power_score(db, current_user.id)
    db.commit()

    from app.models.user import Profile
    profile = db.get(Profile, current_user.id)
    return {
        "user_id": str(current_user.id),
        "stat_points": profile.stat_points if profile else 0,
        "power_score": new_power,
        "rank": profile.rank if profile else "E",
    }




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

        from app.engines.power_engine import calculate_power_score
        from app.models.user import Profile
        
        title_uuid = uuid.UUID(request.title_id)
        service.equip_title(uow, current_user.id, title_uuid)
        
        new_power = calculate_power_score(db, current_user.id)
        profile = db.get(Profile, current_user.id)
        if profile:
            profile.power_score = new_power
            db.add(profile)
        db.commit()

        return {
            "user_id": str(current_user.id),
            "stat_points": profile.stat_points if profile else 0,
            "power_score": new_power,
            "rank": str(profile.rank) if profile else "E",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/dashboard")
def get_hunter_dashboard(
    inventory_limit: int = Query(50, ge=1, le=100),
    timeline_limit: int = Query(50, ge=1, le=100),
    notifications_limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve bounded dashboard overview for the authenticated hunter (excludes soft-deleted items)."""
    from sqlalchemy import select

    from app.engines.rank_engine import get_next_rank_progress
    from app.models.user import InventoryItem, Profile

    profile = db.get(Profile, current_user.id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found.")

    items = db.execute(
        select(InventoryItem)
        .where(
            InventoryItem.user_id == current_user.id,
            InventoryItem.deleted_at.is_(None),
        )
        .order_by(InventoryItem.acquired_at.desc(), InventoryItem.id.desc())
        .limit(inventory_limit)
    ).scalars().all()

    inventory_data = [
        {
            "id": str(i.id),
            "item_name": i.item_name,
            "item_type": i.item_type.value,
            "quantity": i.quantity,
            "rarity": i.rarity,
            "power_bonus": i.power_bonus,
            "is_equipped": i.is_equipped,
        }
        for i in items
    ]

    next_progress = get_next_rank_progress(profile.power_score)

    from app.engines.xp_engine import get_today_xp
    from app.models.user import HunterAttribute, HunterTimeline, Notification

    attrs = db.execute(
        select(HunterAttribute).where(HunterAttribute.profile_id == current_user.id)
    ).scalars().all()

    attributes_data = [
        {"name": a.name, "current_value": a.current_value} for a in attrs
    ]

    timeline_entries = db.execute(
        select(HunterTimeline)
        .where(HunterTimeline.user_id == current_user.id)
        .order_by(HunterTimeline.created_at.desc(), HunterTimeline.id.desc())
        .limit(timeline_limit)
    ).scalars().all()
    timeline_data = [
        {
            "id": str(t.id),
            "event_type": t.event_type.value if hasattr(t.event_type, "value") else str(t.event_type),
            "title": t.title,
            "details": t.details,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in timeline_entries
    ]

    notifications_entries = db.execute(
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(notifications_limit)
    ).scalars().all()
    notifications_data = [
        {
            "id": str(n.id),
            "title": n.title,
            "message": n.message,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat() if n.created_at else None,
        }
        for n in notifications_entries
    ]

    today_xp = get_today_xp(db, current_user.id)

    return {
        "user_id": str(current_user.id),
        "username": current_user.username,
        "level": profile.level,
        "xp": profile.xp,
        "today_xp": today_xp,
        "power_score": profile.power_score,
        "rank": str(profile.rank),
        "class_type": profile.class_type.value if hasattr(profile.class_type, "value") else str(profile.class_type),
        "next_rank_progress": next_progress,
        "title": profile.title,
        "streak": profile.streak,
        "stat_points": profile.stat_points,
        "gold": profile.gold,
        "health": profile.health,
        "max_health": profile.max_health,
        "energy": profile.energy,
        "max_energy": profile.max_energy,
        "attributes": attributes_data,
        "inventory": inventory_data,
        "timeline": timeline_data,
        "notifications": notifications_data,
    }



