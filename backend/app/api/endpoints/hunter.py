from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.stats import DashboardResponse, AttributeSpend
from app.services.gamification_service import DashboardService
from app.engines.attribute_engine import spend_attribute_points
from app.engines.power_engine import calculate_power_score
from app.core.events.base_event import DomainEvent
from app.core.events.event_types import EventType
from app.core.events.event_bus import event_bus

router = APIRouter()


@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    summary="Get Hunter system dashboard status",
)
def get_hunter_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
) -> DashboardResponse:
    """
    Returns the Solo Leveling themed dashboard for the currently authenticated hunter.
    """
    try:
        data = DashboardService.get_dashboard(db, current_user.id)
        return DashboardResponse.model_validate(data)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e)
        )


@router.post(
    "/attributes/spend",
    response_model=dict,
    summary="Spend accumulated attribute points",
)
def spend_attributes(
    request: AttributeSpend,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
) -> dict:
    """
    Spends the hunter's unspent attribute points.
    """
    try:
        points = request.model_dump()
        spend_attribute_points(db, current_user.id, points)
        
        # Recalculate power score and rank
        calculate_power_score(db, current_user.id)
        
        # Publish event to trigger downstream subscriber checks
        stats_event = DomainEvent(
            event_type=EventType.STATS_UPDATED,
            user_id=current_user.id,
            source="AttributeSpend",
            data={"reason": "Points Allocated"}
        )
        event_bus.publish(db, stats_event)
        
        db.commit()
        return {
            "status": "success",
            "message": "Attribute points allocated successfully."
        }
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e)
        )
