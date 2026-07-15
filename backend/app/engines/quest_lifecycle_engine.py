import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.core.events import (
    QuestAcceptedEvent,
    QuestArchivedEvent,
    QuestCompletedEvent,
    QuestExpiredEvent,
    QuestFailedEvent,
    QuestRewardedEvent,
    QuestStartedEvent,
    QuestVerifiedEvent,
)
from app.core.events.base_event import DomainEvent
from app.core.unit_of_work import AbstractUnitOfWork
from app.models.quest import HunterQuest, QuestStatus, RewardType

logger = logging.getLogger(__name__)


# =====================================================================
# 1. CUSTOM DOMAIN EXCEPTIONS
# =====================================================================


class QuestDomainException(Exception):
    """Base exception for Quest domain logic."""

    pass


class InvalidQuestStateTransition(QuestDomainException):
    def __init__(self, current_status: QuestStatus, target_status: QuestStatus):
        super().__init__(
            f"Cannot transition quest state from {current_status.value} to {target_status.value}"
        )


class QuestAlreadyRewarded(QuestDomainException):
    def __init__(self):
        super().__init__("Quest has already been rewarded.")


class QuestExpired(QuestDomainException):
    def __init__(self):
        super().__init__("Quest has expired.")


class QuestVerificationFailed(QuestDomainException):
    def __init__(self, message: str):
        super().__init__(f"Quest verification failed: {message}")


class QuestAlreadyArchived(QuestDomainException):
    def __init__(self):
        super().__init__("Quest is already archived.")


# =====================================================================
# 2. VERIFICATION RESULT DATACLASS
# =====================================================================


@dataclass
class VerificationResult:
    success: bool
    message: str
    evidence: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LifecycleBatchResult:
    processed_count: int
    skipped_count: int
    failed_count: int
    events: List[DomainEvent] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    failed_ids: List[uuid.UUID] = field(default_factory=list)


# =====================================================================
# 3. PROGRESS STRATEGIES
# =====================================================================


class ProgressStrategy(ABC):
    @abstractmethod
    def calculate_progress(
        self, current: int, increment: int, target: int
    ) -> Tuple[int, float]:
        pass


class CounterProgressStrategy(ProgressStrategy):
    """
    Standard increment-based progress tracker.
    """

    def calculate_progress(
        self, current: int, increment: int, target: int
    ) -> Tuple[int, float]:
        new_current = max(0, current + increment)
        if target <= 0:
            return new_current, 100.0
        percentage = min(100.0, (new_current / target) * 100.0)
        return new_current, round(percentage, 2)


# =====================================================================
# 4. QUEST VERIFIER
# =====================================================================


class QuestVerifier(ABC):
    @abstractmethod
    def verify(self, hunter_quest: HunterQuest) -> VerificationResult:
        pass


class RuleBasedQuestVerifier(QuestVerifier):
    """
    MVP rule-based verifier matching current vs target progress bounds.
    """

    def verify(self, hunter_quest: HunterQuest) -> VerificationResult:
        if hunter_quest.current_progress >= hunter_quest.target_progress:
            return VerificationResult(
                success=True,
                message="Quest target progress criteria met.",
                evidence={
                    "current": hunter_quest.current_progress,
                    "target": hunter_quest.target_progress,
                },
            )
        return VerificationResult(
            success=False,
            message="Target progress has not been achieved.",
            evidence={
                "current": hunter_quest.current_progress,
                "target": hunter_quest.target_progress,
            },
        )


# =====================================================================
# 5. REPOSITORY INTERFACES
# =====================================================================


class HunterQuestLifecycleRepository(ABC):
    @abstractmethod
    def get_hunter_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:
        pass

    @abstractmethod
    def save(self, uow: AbstractUnitOfWork, hunter_quest: HunterQuest) -> HunterQuest:
        pass


class SQLAlchemyHunterQuestLifecycleRepository(HunterQuestLifecycleRepository):
    def get_hunter_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:
        return uow.db.get(HunterQuest, hunter_quest_id)

    def save(self, uow: AbstractUnitOfWork, hunter_quest: HunterQuest) -> HunterQuest:
        uow.db.add(hunter_quest)
        uow.db.flush()
        return hunter_quest


# =====================================================================
# 6. LIFECYCLE ENGINE ORCHESTRATOR
# =====================================================================


class QuestLifecycleEngine:
    """
    FSM-enforced core engine coordinating transition validations and transactional audits.
    """

    def __init__(
        self,
        repository: HunterQuestLifecycleRepository = SQLAlchemyHunterQuestLifecycleRepository(),
        verifier: QuestVerifier = RuleBasedQuestVerifier(),
        progress_strategy: ProgressStrategy = CounterProgressStrategy(),
    ):
        self.repository = repository
        self.verifier = verifier
        self.progress_strategy = progress_strategy

    def accept_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Transition: AVAILABLE -> ACCEPTED
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        if hq.status != QuestStatus.AVAILABLE:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.ACCEPTED)

        hq.status = QuestStatus.ACCEPTED
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(uow, hq)

        # Build Event
        event = QuestAcceptedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
        return hq, [event]

    def start_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Transition: ACCEPTED -> IN_PROGRESS
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        if hq.status != QuestStatus.ACCEPTED:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.IN_PROGRESS)

        hq.status = QuestStatus.IN_PROGRESS
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(uow, hq)

        # Build Event
        event = QuestStartedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
        return hq, [event]

    def update_progress(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID, increment: int
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Calculates new progress indices.
        If completion target is reached, automatically submits quest (transitions to COMPLETED).
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        events: List[DomainEvent] = []

        # Check active states
        if hq.status not in [QuestStatus.ACCEPTED, QuestStatus.IN_PROGRESS]:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.IN_PROGRESS)

        # If ACCEPTED, start the quest automatically on progress update
        if hq.status == QuestStatus.ACCEPTED:
            hq.status = QuestStatus.IN_PROGRESS
            events.append(QuestStartedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id))

        # Calculate progress
        new_curr, new_pct = self.progress_strategy.calculate_progress(
            hq.current_progress, increment, hq.target_progress
        )
        hq.current_progress = new_curr
        hq.completion_percentage = new_pct
        hq.last_updated = datetime.now(timezone.utc)

        # If completed, transition to COMPLETED
        if hq.completion_percentage >= 100.0:
            hq.status = QuestStatus.COMPLETED
            events.append(
                QuestCompletedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
            )

        self.repository.save(uow, hq)
        return hq, events

    def verify_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Transition: COMPLETED -> VERIFIED
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        if hq.status != QuestStatus.COMPLETED:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.VERIFIED)

        res = self.verifier.verify(hq)
        if not res.success:
            raise QuestVerificationFailed(res.message)

        hq.status = QuestStatus.VERIFIED
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(uow, hq)

        # Build Event
        event = QuestVerifiedEvent(
            user_id=hq.hunter_id,
            quest_id=hq.quest_id,
            data={"evidence": res.evidence, "message": res.message},
        )
        return hq, [event]

    def reward_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Transition: VERIFIED -> REWARDED
        Idempotency check: returns early if already rewarded/archived.
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        events: List[DomainEvent] = []

        # Idempotent Lock check
        if hq.status in [QuestStatus.REWARDED, QuestStatus.ARCHIVED]:
            return hq, events

        if hq.status != QuestStatus.VERIFIED:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.REWARDED)

        # Extract rewards from relation for snapshotting
        rewards_data = []
        xp_earned = 0
        gold_earned = 0
        if hq.quest and hq.quest.rewards:
            for r in hq.quest.rewards:
                rewards_data.append(
                    {
                        "reward_type": r.reward_type.value,
                        "value": r.value,
                        "metadata": r.metadata_json,
                    }
                )
                if r.reward_type == RewardType.XP:
                    xp_earned += r.value
                elif r.reward_type == RewardType.GOLD:
                    gold_earned += r.value

        # Delegate reward execution to RewardEngine
        from app.engines.reward_engine import RewardCommand, RewardEngine, RewardSource

        commands = []
        if hq.quest and hq.quest.rewards:
            for r in hq.quest.rewards:
                commands.append(
                    RewardCommand(
                        reward_type=r.reward_type,
                        value=r.value,
                        metadata=r.metadata_json or {},
                    )
                )

        reward_engine = RewardEngine()
        reward_engine.grant_rewards(
            db=uow.db,
            user_id=hq.hunter_id,
            commands=commands,
            source=RewardSource.QUEST,
            quest_id=hq.quest_id,
        )

        # Transition status after successful reward distribution
        hq.status = QuestStatus.REWARDED
        hq.completed_at = datetime.now(timezone.utc)
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(uow, hq)

        # Dispatch reward events for subscribers
        event = QuestRewardedEvent(
            user_id=hq.hunter_id,
            quest_id=hq.quest_id,
            data={
                "xp_earned": xp_earned,
                "gold_earned": gold_earned,
                "rewards_snapshot": rewards_data,
            },
        )
        events.append(event)
        return hq, events

    def archive_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Transition: REWARDED/FAILED -> ARCHIVED
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        if hq.status in [QuestStatus.ARCHIVED]:
            return hq, []

        if hq.status not in [QuestStatus.REWARDED, QuestStatus.FAILED]:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.ARCHIVED)

        hq.status = QuestStatus.ARCHIVED
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(uow, hq)

        # Build Event
        event = QuestArchivedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
        return hq, [event]

    def fail_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID, reason: str
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Transition: Active -> FAILED
        """
        hq = self._get_and_validate(uow, hunter_quest_id)

        # Can only fail uncompleted, unrewarded quests
        active_states = [
            QuestStatus.AVAILABLE,
            QuestStatus.ACCEPTED,
            QuestStatus.IN_PROGRESS,
            QuestStatus.COMPLETED,
            QuestStatus.VERIFIED,
        ]
        if hq.status not in active_states:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.FAILED)

        hq.status = QuestStatus.FAILED
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(uow, hq)

        # Build Event
        event = QuestFailedEvent(
            user_id=hq.hunter_id, quest_id=hq.quest_id, reason=reason
        )
        return hq, [event]

    def expire_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Evaluates deadlines and triggers failure transitions if past expiration bounds.
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        events: List[DomainEvent] = []

        # Check active states
        active_states = [
            QuestStatus.AVAILABLE,
            QuestStatus.ACCEPTED,
            QuestStatus.IN_PROGRESS,
            QuestStatus.COMPLETED,
            QuestStatus.VERIFIED,
        ]
        if hq.status not in active_states:
            return hq, events

        if hq.expires_at:
            expires_at = hq.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > expires_at:
                hq.status = QuestStatus.FAILED
                hq.last_updated = datetime.now(timezone.utc)
                self.repository.save(uow, hq)

            # Emit expired
            event = QuestExpiredEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
            events.append(event)
        return hq, events

    # =====================================================================
    # BATCH OPERATIONS
    # =====================================================================

    def fail_quests(
        self, uow: AbstractUnitOfWork, quests: List[HunterQuest], reason: str
    ) -> LifecycleBatchResult:
        processed = 0
        skipped = 0
        failed = 0
        events: List[DomainEvent] = []
        warnings: List[str] = []
        failed_ids: List[uuid.UUID] = []

        for hq in quests:
            try:
                # Use fail_quest transition
                _, transition_events = self.fail_quest(uow, hq.id, reason)
                events.extend(transition_events)
                processed += 1
            except Exception as e:
                warnings.append(
                    f"Failed to transition quest {hq.id} to FAILED: {str(e)}"
                )
                failed += 1
                failed_ids.append(hq.id)

        return LifecycleBatchResult(
            processed_count=processed,
            skipped_count=skipped,
            failed_count=failed,
            events=events,
            warnings=warnings,
            failed_ids=failed_ids,
        )

    def archive_quests(
        self, uow: AbstractUnitOfWork, quests: List[HunterQuest]
    ) -> LifecycleBatchResult:
        processed = 0
        skipped = 0
        failed = 0
        events: List[DomainEvent] = []
        warnings: List[str] = []
        failed_ids: List[uuid.UUID] = []

        for hq in quests:
            try:
                # Use archive_quest transition
                _, transition_events = self.archive_quest(uow, hq.id)
                events.extend(transition_events)
                processed += 1
            except Exception as e:
                warnings.append(
                    f"Failed to transition quest {hq.id} to ARCHIVED: {str(e)}"
                )
                failed += 1
                failed_ids.append(hq.id)

        return LifecycleBatchResult(
            processed_count=processed,
            skipped_count=skipped,
            failed_count=failed,
            events=events,
            warnings=warnings,
            failed_ids=failed_ids,
        )

    def _get_and_validate(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> HunterQuest:
        hq = self.repository.get_hunter_quest(uow, hunter_quest_id)
        if not hq:
            raise ValueError(f"Hunter quest with ID '{hunter_quest_id}' not found.")
        return hq
