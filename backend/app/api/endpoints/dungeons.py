import math
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.dungeon_engine import (
    ActiveRaidExistsException,
    DungeonAccessDeniedException,
    DungeonEngine,
    InvalidRaidStateException,
    RaidExpiredException,
)
from app.models.user import User
from app.policies.dungeon_access_policy import DungeonAccessPolicy
from app.repositories.dungeon_raid_repository import SQLAlchemyDungeonRaidRepository
from app.repositories.dungeon_repository import SQLAlchemyDungeonRepository
from app.repositories.inventory_repository import SQLAlchemyInventoryRepository
from app.schemas.dungeon import (
    DungeonInstanceResponse,
    DungeonRaidHistoryResponse,
    DungeonRaidResponse,
)
from app.services.dungeon_service import (
    DungeonCommandService,
    DungeonQueryService,
    InventoryService,
)

router = APIRouter()


@router.get("", response_model=List[DungeonInstanceResponse])
def list_eligible_gates(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieves all open gates in the world that the Hunter is eligible to enter.
    """
    query_service = DungeonQueryService(
        dungeon_repository=SQLAlchemyDungeonRepository(),
        dungeon_raid_repository=SQLAlchemyDungeonRaidRepository(),
        dungeon_access_policy=DungeonAccessPolicy(),
    )
    instances = query_service.list_eligible_gates(db, current_user.id)
    return instances


@router.get("/raid/active", response_model=Optional[DungeonRaidResponse])
def get_active_raid(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieves the currently active raid session for the authenticated user, if any.
    """
    query_service = DungeonQueryService(
        dungeon_repository=SQLAlchemyDungeonRepository(),
        dungeon_raid_repository=SQLAlchemyDungeonRaidRepository(),
        dungeon_access_policy=DungeonAccessPolicy(),
    )
    raid = query_service.get_active_raid(db, current_user.id)
    if raid:
        return DungeonRaidResponse.from_orm_entity(raid)
    return None


@router.get("/raid/history", response_model=DungeonRaidHistoryResponse)
def get_raid_history(
    page: int = 1,
    page_size: int = 10,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieves paginated raid history records for the user.
    """
    query_service = DungeonQueryService(
        dungeon_repository=SQLAlchemyDungeonRepository(),
        dungeon_raid_repository=SQLAlchemyDungeonRaidRepository(),
        dungeon_access_policy=DungeonAccessPolicy(),
    )
    items, total = query_service.get_raid_history(db, current_user.id, page, page_size)
    total_pages = math.ceil(total / page_size) if page_size > 0 else 0
    return DungeonRaidHistoryResponse(
        items=[DungeonRaidResponse.from_orm_entity(it) for it in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post("/raid/{instance_id}", response_model=DungeonRaidResponse, status_code=status.HTTP_201_CREATED)
def start_raid(
    instance_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Attempts to start a dungeon raid instance. Requires rank eligibility check
    and consumption of a matching rank key from the inventory.
    """
    uow = SQLAlchemyUnitOfWork(db)
    inv_service = InventoryService(SQLAlchemyInventoryRepository())
    cmd_service = DungeonCommandService(
        dungeon_repository=SQLAlchemyDungeonRepository(),
        dungeon_raid_repository=SQLAlchemyDungeonRaidRepository(),
        inventory_service=inv_service,
        dungeon_engine=DungeonEngine(),
        dungeon_access_policy=DungeonAccessPolicy(),
    )
    try:
        raid = cmd_service.start_raid(uow, current_user.id, instance_id)
        return DungeonRaidResponse.from_orm_entity(raid)
    except ActiveRaidExistsException as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except DungeonAccessDeniedException as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.post("/raid/{raid_id}/complete", response_model=DungeonRaidResponse)
def complete_raid(
    raid_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Completes the active timed dungeon raid. Automatically awards XP/Gold if
    within time limit, else flags as failed/expired.
    """
    uow = SQLAlchemyUnitOfWork(db)
    inv_service = InventoryService(SQLAlchemyInventoryRepository())
    cmd_service = DungeonCommandService(
        dungeon_repository=SQLAlchemyDungeonRepository(),
        dungeon_raid_repository=SQLAlchemyDungeonRaidRepository(),
        inventory_service=inv_service,
        dungeon_engine=DungeonEngine(),
        dungeon_access_policy=DungeonAccessPolicy(),
    )
    try:
        raid = cmd_service.complete_raid(uow, current_user.id, raid_id)
        return DungeonRaidResponse.from_orm_entity(raid)
    except RaidExpiredException as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except InvalidRaidStateException as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
