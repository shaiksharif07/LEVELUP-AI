import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.events.event_bus import event_bus
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.dungeon_engine import (
    DungeonEngine,
    ActiveRaidExistsException,
    DungeonAccessDeniedException,
)
from app.models.dungeon import (
    DungeonInstance,
    DungeonInstanceStatus,
    DungeonRaid,
    DungeonRaidStatus,
)
from app.models.user import Profile, HunterRank
from app.policies.dungeon_access_policy import DungeonAccessPolicy
from app.repositories.dungeon_raid_repository import DungeonRaidRepository
from app.repositories.dungeon_repository import DungeonRepository
from app.repositories.inventory_repository import InventoryRepository


class InventoryService:
    def __init__(self, inventory_repository: InventoryRepository):
        self.inventory_repository = inventory_repository

    def consume_dungeon_key(
        self, uow: AbstractUnitOfWork, user_id: uuid.UUID, rank: HunterRank
    ) -> None:
        """
        Locates and consumes a key of matching rank from the hunter's inventory.
        """
        key_item = self.inventory_repository.get_key_by_rank(uow, user_id, rank)
        if not key_item:
            raise ValueError(f"Required dungeon key for Rank {rank.value} is missing from inventory.")

        key_item.quantity -= 1
        if key_item.quantity <= 0:
            uow.db.delete(key_item)
        else:
            self.inventory_repository.save(uow, key_item)


class DungeonCommandService:
    def __init__(
        self,
        dungeon_repository: DungeonRepository,
        dungeon_raid_repository: DungeonRaidRepository,
        inventory_service: InventoryService,
        dungeon_engine: DungeonEngine,
        dungeon_access_policy: DungeonAccessPolicy,
    ):
        self.dungeon_repository = dungeon_repository
        self.dungeon_raid_repository = dungeon_raid_repository
        self.inventory_service = inventory_service
        self.dungeon_engine = dungeon_engine
        self.dungeon_access_policy = dungeon_access_policy

    def start_raid(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, instance_id: uuid.UUID
    ) -> DungeonRaid:
        """
        Spawns a new timed raid session after verifying active raid limits,
        rank qualifications, and consuming the necessary dungeon key.
        """
        with uow:
            # 1. Enforce single active raid constraint
            active = self.dungeon_raid_repository.find_active_raid_by_hunter(uow, hunter_id)
            if active:
                raise ActiveRaidExistsException()

            # 2. Get Hunter Profile
            profile = uow.db.get(Profile, hunter_id)
            if not profile:
                raise ValueError("Hunter profile not found.")

            # 3. Get Dungeon Instance
            instance = self.dungeon_repository.get_instance_by_id(uow, instance_id)
            if not instance or instance.status != DungeonInstanceStatus.OPEN:
                raise ValueError("Dungeon gate is not open or does not exist.")

            # 4. Validate entry eligibility using DungeonAccessPolicy
            decision = self.dungeon_access_policy.can_access(profile, instance.template)
            if not decision.allowed:
                raise DungeonAccessDeniedException(decision.reason or "Rank eligibility validation failed.")

            # 5. Consume key from inventory
            self.inventory_service.consume_dungeon_key(uow, hunter_id, instance.template.rank_requirement)

            # 6. Initialize raid
            result = self.dungeon_engine.start_raid(instance, hunter_id, datetime.now(timezone.utc))
            
            # Transition instance status
            instance.status = DungeonInstanceStatus.RAIDING
            self.dungeon_repository.save_instance(uow, instance)
            
            # Save raid session
            raid = self.dungeon_raid_repository.save(uow, result.entity)

        # Post-commit event publishing
        for event in result.events:
            event_bus.publish(uow.db, event)

        return raid

    def complete_raid(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, raid_id: uuid.UUID
    ) -> DungeonRaid:
        """
        Completes an active timed raid and transitions instance status.
        """
        with uow:
            raid = self.dungeon_raid_repository.get_by_id(uow, raid_id)
            if not raid or raid.hunter_id != hunter_id:
                raise ValueError("Dungeon raid session not found.")

            result = self.dungeon_engine.complete_raid(raid, datetime.now(timezone.utc))

            # Transition instance status
            if raid.status == DungeonRaidStatus.COMPLETED:
                raid.instance.status = DungeonInstanceStatus.CLEARED
            else:
                raid.instance.status = DungeonInstanceStatus.EXPIRED
                
            self.dungeon_repository.save_instance(uow, raid.instance)
            raid = self.dungeon_raid_repository.save(uow, result.entity)

        # Post-commit event publishing
        for event in result.events:
            event_bus.publish(uow.db, event)

        return raid


class DungeonMaintenanceService:
    def __init__(
        self,
        dungeon_repository: DungeonRepository,
        dungeon_raid_repository: DungeonRaidRepository,
        dungeon_engine: DungeonEngine,
    ):
        self.dungeon_repository = dungeon_repository
        self.dungeon_raid_repository = dungeon_raid_repository
        self.dungeon_engine = dungeon_engine

    def expire_raids(self, uow: AbstractUnitOfWork) -> int:
        """
        Periodic job failing all active raids that have exceeded their expires_at threshold.
        """
        processed_count = 0
        events_to_publish = []

        with uow:
            expired_raids = self.dungeon_raid_repository.find_expired_raids(
                uow, datetime.now(timezone.utc)
            )
            for raid in expired_raids:
                result = self.dungeon_engine.fail_raid(raid, "Time Limit Exceeded")
                raid.instance.status = DungeonInstanceStatus.EXPIRED
                self.dungeon_repository.save_instance(uow, raid.instance)
                self.dungeon_raid_repository.save(uow, result.entity)
                events_to_publish.extend(result.events)
                processed_count += 1

        # Post-commit event publishing
        for event in events_to_publish:
            event_bus.publish(uow.db, event)

        return processed_count


class DungeonQueryService:
    def __init__(
        self,
        dungeon_repository: DungeonRepository,
        dungeon_raid_repository: DungeonRaidRepository,
        dungeon_access_policy: DungeonAccessPolicy,
    ):
        self.dungeon_repository = dungeon_repository
        self.dungeon_raid_repository = dungeon_raid_repository
        self.dungeon_access_policy = dungeon_access_policy

    def list_eligible_gates(self, db: Session, user_id: uuid.UUID) -> List[DungeonInstance]:
        """
        Lists open dungeon gates that the hunter is qualified to enter.
        """
        profile = db.get(Profile, user_id)
        if not profile:
            return []

        # We need to query instances in status OPEN
        stmt = select(DungeonInstance).where(DungeonInstance.status == DungeonInstanceStatus.OPEN)
        instances = db.execute(stmt).scalars().all()

        eligible = []
        for inst in instances:
            decision = self.dungeon_access_policy.can_access(profile, inst.template)
            if decision.allowed:
                eligible.append(inst)

        return eligible

    def get_active_raid(self, db: Session, user_id: uuid.UUID) -> Optional[DungeonRaid]:
        """
        Retrieves the current active raid session for a user.
        """
        stmt = select(DungeonRaid).where(
            DungeonRaid.hunter_id == user_id,
            DungeonRaid.status == DungeonRaidStatus.ACTIVE,
        )
        return db.execute(stmt).scalars().first()

    def get_raid_history(
        self, db: Session, user_id: uuid.UUID, page: int, page_size: int
    ) -> Tuple[List[DungeonRaid], int]:
        """
        Retrieves paginated completed/failed dungeon history for a user.
        """
        # Count total
        from sqlalchemy import func
        count_stmt = select(func.count(DungeonRaid.id)).where(DungeonRaid.hunter_id == user_id)
        total = db.execute(count_stmt).scalar_one()

        # Fetch items
        stmt = (
            select(DungeonRaid)
            .where(DungeonRaid.hunter_id == user_id)
            .order_by(DungeonRaid.started_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(db.execute(stmt).scalars().all())
        return items, total
