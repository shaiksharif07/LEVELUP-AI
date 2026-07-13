from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.user import HunterDashboardResponse, SpendAttributesRequest, ProfileResponse
from app.services.gamification_service import DashboardService, GamificationService

router = APIRouter()


@router.get(
    "/dashboard",
    response_model=HunterDashboardResponse,
    summary="Get Hunter system dashboard status",
)
def get_hunter_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
) -> HunterDashboardResponse:
    """
    Returns the Solo Leveling themed dashboard for the currently authenticated hunter.
    """
    try:
        data = DashboardService.get_dashboard(db, current_user.id)
        return HunterDashboardResponse(**data)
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
    request: SpendAttributesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
) -> dict:
    """
    Spends the hunter's unspent attribute points.
    """
    try:
        points = request.model_dump()
        result = GamificationService.spend_attribute_points(db, current_user.id, points)
        return {
            "status": "success",
            "message": "Attribute points allocated successfully.",
            "profile": ProfileResponse.model_validate(result["new_profile"])
        }
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e)
        )
