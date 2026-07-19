import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Generic, List, TypeVar

from app.core.events.base_event import (
    DomainEvent,
    DungeonRaidCompletedEvent,
    DungeonRaidFailedEvent,
    DungeonRaidRewardedEvent,
    DungeonRaidStartedEvent,
)
from app.models.dungeon import (
    DungeonInstance,
    DungeonRaid,
    DungeonRaidStatus,
)

T = TypeVar("T")


# =====================================================================
# STANDARD ENGINE RESULT VALUE OBJECT
# =====================================================================
@dataclass
class EngineResult(Generic[T]):
    entity: T
    events: List[DomainEvent] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)
    success: bool = True


# =====================================================================
# DUNGEON DOMAIN EXCEPTIONS
# =====================================================================
class DungeonDomainException(Exception):
    """Base exception for Dungeon and Hunter World domain errors."""
    pass


class ActiveRaidExistsException(DungeonDomainException):
    def __init__(self):
        super().__init__("Hunter already has an active dungeon raid in progress.")


class DungeonAccessDeniedException(DungeonDomainException):
    def __init__(self, message: str):
        super().__init__(f"Hunter is not eligible to enter this dungeon: {message}")


class RaidExpiredException(DungeonDomainException):
    def __init__(self):
        super().__init__("Dungeon raid timer has expired.")


class InvalidRaidStateException(DungeonDomainException):
    def __init__(self, current_status: DungeonRaidStatus, action: str):
        super().__init__(
            f"Cannot execute '{action}' on a raid in status '{current_status.value}'."
        )


# =====================================================================
# DUNGEON STATE ENGINE
# =====================================================================
class DungeonEngine:
    def start_raid(
        self, instance: DungeonInstance, hunter_id: uuid.UUID, current_time: datetime
    ) -> EngineResult[DungeonRaid]:
        """
        Initializes a new DungeonRaid session for a hunter in a given gate instance.
        """
        # Ensure UTC timezone
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)

        duration = instance.template.time_limit_seconds
        expires_at = current_time + timedelta(seconds=duration)

        raid = DungeonRaid(
            id=uuid.uuid4(),
            hunter_id=hunter_id,
            instance_id=instance.id,
            status=DungeonRaidStatus.ACTIVE,
            started_at=current_time,
            expires_at=expires_at,
        )

        event = DungeonRaidStartedEvent(
            user_id=hunter_id,
            raid_id=raid.id,
            instance_id=instance.id,
        )

        return EngineResult(
            entity=raid,
            events=[event],
            metrics={"time_limit": duration},
            success=True,
        )

    def complete_raid(
        self, raid: DungeonRaid, current_time: datetime
    ) -> EngineResult[DungeonRaid]:
        """
        Transitions an active raid to COMPLETED state if completed within the time limit.
        """
        if raid.status != DungeonRaidStatus.ACTIVE:
            raise InvalidRaidStateException(raid.status, "complete_raid")

        # Ensure UTC timezone
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        if raid.expires_at.tzinfo is None:
            raid.expires_at = raid.expires_at.replace(tzinfo=timezone.utc)

        # Check expiration
        if current_time > raid.expires_at:
            self.fail_raid(raid, "Time Limit Exceeded")
            raise RaidExpiredException()

        raid.status = DungeonRaidStatus.COMPLETED
        raid.completed_at = current_time

        started_at = raid.started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        elapsed = (current_time - started_at).total_seconds()

        event = DungeonRaidCompletedEvent(
            user_id=raid.hunter_id,
            raid_id=raid.id,
            elapsed_seconds=max(0.0, elapsed),
        )

        return EngineResult(
            entity=raid,
            events=[event],
            metrics={"elapsed_seconds": elapsed},
            success=True,
        )

    def fail_raid(self, raid: DungeonRaid, reason: str) -> EngineResult[DungeonRaid]:
        """
        Transitions an active raid to FAILED state.
        """
        if raid.status != DungeonRaidStatus.ACTIVE:
            raise InvalidRaidStateException(raid.status, "fail_raid")

        raid.status = DungeonRaidStatus.FAILED

        event = DungeonRaidFailedEvent(
            user_id=raid.hunter_id,
            raid_id=raid.id,
            reason=reason,
        )

        return EngineResult(
            entity=raid,
            events=[event],
            metrics={"failure_reason": reason},
            success=True,
        )

    def finalize_rewards(
        self, raid: DungeonRaid, reward_context: Dict[str, Any]
    ) -> EngineResult[DungeonRaid]:
        """
        Finalizes the raid state to REWARDED and logs structural reward metadata.
        """
        if raid.status != DungeonRaidStatus.COMPLETED:
            raise InvalidRaidStateException(raid.status, "finalize_rewards")

        raid.status = DungeonRaidStatus.REWARDED
        raid.reward_context = reward_context

        event = DungeonRaidRewardedEvent(
            user_id=raid.hunter_id,
            raid_id=raid.id,
            xp_earned=reward_context.get("final_xp", 0),
            gold_earned=reward_context.get("final_gold", 0),
            reward_context=reward_context,
        )

        return EngineResult(
            entity=raid,
            events=[event],
            success=True,
        )
