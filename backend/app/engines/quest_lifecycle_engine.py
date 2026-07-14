import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.events import (
    QuestAcceptedEvent,
    QuestArchivedEvent,
    QuestCompletedEvent,
    QuestExpiredEvent,
    QuestFailedEvent,
    QuestRewardedEvent,
    QuestStartedEvent,
    QuestVerifiedEvent,
    event_bus,
)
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
        self, db: Session, hunter_quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:
        pass

    @abstractmethod
    def save(self, db: Session, hunter_quest: HunterQuest) -> HunterQuest:
        pass


class SQLAlchemyHunterQuestLifecycleRepository(HunterQuestLifecycleRepository):
    def get_hunter_quest(
        self, db: Session, hunter_quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:
        return db.get(HunterQuest, hunter_quest_id)

    def save(self, db: Session, hunter_quest: HunterQuest) -> HunterQuest:
        db.add(hunter_quest)
        db.flush()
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

    def accept_quest(self, db: Session, hunter_quest_id: uuid.UUID) -> HunterQuest:
        """
        Transition: AVAILABLE -> ACCEPTED
        """
        hq = self._get_and_validate(db, hunter_quest_id)
        if hq.status != QuestStatus.AVAILABLE:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.ACCEPTED)

        hq.status = QuestStatus.ACCEPTED
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(db, hq)

        # Publish Event
        event = QuestAcceptedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
        event_bus.publish(db, event)
        return hq

    def start_quest(self, db: Session, hunter_quest_id: uuid.UUID) -> HunterQuest:
        """
        Transition: ACCEPTED -> IN_PROGRESS
        """
        hq = self._get_and_validate(db, hunter_quest_id)
        if hq.status != QuestStatus.ACCEPTED:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.IN_PROGRESS)

        hq.status = QuestStatus.IN_PROGRESS
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(db, hq)

        # Publish Event
        event = QuestStartedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
        event_bus.publish(db, event)
        return hq

    def update_progress(
        self, db: Session, hunter_quest_id: uuid.UUID, increment: int
    ) -> HunterQuest:
        """
        Calculates new progress indices.
        If completion target is reached, automatically submits quest (transitions to COMPLETED).
        """
        hq = self._get_and_validate(db, hunter_quest_id)

        # Check active states
        if hq.status not in [QuestStatus.ACCEPTED, QuestStatus.IN_PROGRESS]:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.IN_PROGRESS)

        # If ACCEPTED, start the quest automatically on progress update
        if hq.status == QuestStatus.ACCEPTED:
            hq.status = QuestStatus.IN_PROGRESS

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
            event = QuestCompletedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
            event_bus.publish(db, event)

        self.repository.save(db, hq)
        return hq

    def verify_quest(self, db: Session, hunter_quest_id: uuid.UUID) -> HunterQuest:
        """
        Transition: COMPLETED -> VERIFIED
        """
        hq = self._get_and_validate(db, hunter_quest_id)
        if hq.status != QuestStatus.COMPLETED:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.VERIFIED)

        res = self.verifier.verify(hq)
        if not res.success:
            raise QuestVerificationFailed(res.message)

        hq.status = QuestStatus.VERIFIED
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(db, hq)

        # Publish Event
        event = QuestVerifiedEvent(
            user_id=hq.hunter_id,
            quest_id=hq.quest_id,
            data={"evidence": res.evidence, "message": res.message},
        )
        event_bus.publish(db, event)
        return hq

    def reward_quest(self, db: Session, hunter_quest_id: uuid.UUID) -> HunterQuest:
        """
        Transition: VERIFIED -> REWARDED
        Idempotency check: returns early if already rewarded/archived.
        """
        hq = self._get_and_validate(db, hunter_quest_id)

        # Idempotent Lock check
        if hq.status in [QuestStatus.REWARDED, QuestStatus.ARCHIVED]:
            return hq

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
            db=db,
            user_id=hq.hunter_id,
            commands=commands,
            source=RewardSource.QUEST,
            quest_id=hq.quest_id,
        )

        # Transition status after successful reward distribution
        hq.status = QuestStatus.REWARDED
        hq.completed_at = datetime.now(timezone.utc)
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(db, hq)
        db.commit()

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
        event_bus.publish(db, event)
        return hq

    def archive_quest(self, db: Session, hunter_quest_id: uuid.UUID) -> HunterQuest:
        """
        Transition: REWARDED/FAILED -> ARCHIVED
        """
        hq = self._get_and_validate(db, hunter_quest_id)
        if hq.status in [QuestStatus.ARCHIVED]:
            return hq

        if hq.status not in [QuestStatus.REWARDED, QuestStatus.FAILED]:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.ARCHIVED)

        hq.status = QuestStatus.ARCHIVED
        hq.last_updated = datetime.now(timezone.utc)
        self.repository.save(db, hq)

        # Publish Event
        event = QuestArchivedEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
        event_bus.publish(db, event)
        return hq

    def fail_quest(
        self, db: Session, hunter_quest_id: uuid.UUID, reason: str
    ) -> HunterQuest:
        """
        Transition: Active -> FAILED
        """
        hq = self._get_and_validate(db, hunter_quest_id)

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
        self.repository.save(db, hq)

        # Publish Event
        event = QuestFailedEvent(
            user_id=hq.hunter_id, quest_id=hq.quest_id, reason=reason
        )
        event_bus.publish(db, event)
        return hq

    def expire_quest(self, db: Session, hunter_quest_id: uuid.UUID) -> HunterQuest:
        """
        Evaluates deadlines and triggers failure transitions if past expiration bounds.
        """
        hq = self._get_and_validate(db, hunter_quest_id)

        # Check active states
        active_states = [
            QuestStatus.AVAILABLE,
            QuestStatus.ACCEPTED,
            QuestStatus.IN_PROGRESS,
            QuestStatus.COMPLETED,
            QuestStatus.VERIFIED,
        ]
        if hq.status not in active_states:
            return hq

        if hq.expires_at:
            expires_at = hq.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > expires_at:
                hq.status = QuestStatus.FAILED
                hq.last_updated = datetime.now(timezone.utc)
                self.repository.save(db, hq)

            # Emit expired
            event = QuestExpiredEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
            event_bus.publish(db, event)
        return hq

    def _get_and_validate(self, db: Session, hunter_quest_id: uuid.UUID) -> HunterQuest:
        hq = self.repository.get_hunter_quest(db, hunter_quest_id)
        if not hq:
            raise ValueError(f"Hunter quest with ID '{hunter_quest_id}' not found.")
        return hq
