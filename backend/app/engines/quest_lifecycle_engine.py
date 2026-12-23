import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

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
from app.models.quest import (
    HunterQuest,
    HunterQuestObjective,
    QuestClaim,
    QuestHistory,
    QuestStatus,
    RewardType,
)
from app.models.user import Profile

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

    def get_hunter_quest_for_update(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Optional[HunterQuest]:
        stmt = (
            select(HunterQuest)
            .options(selectinload(HunterQuest.objectives))
            .where(HunterQuest.id == hunter_quest_id)
        )
        bind = uow.db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return uow.db.execute(stmt).scalars().first()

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

    def _ensure_utc(self, dt: Optional[datetime]) -> Optional[datetime]:
        if dt is None:
            return None
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt

    def _check_prerequisites(self, uow: AbstractUnitOfWork, hq: HunterQuest) -> None:
        quest = hq.quest
        if quest is None:
            return
        if quest.min_level > 1:
            profile = uow.db.get(Profile, hq.hunter_id)
            if profile is not None and profile.level < quest.min_level:
                raise QuestDomainException(
                    f"Level {quest.min_level} required to accept this quest."
                )
        if quest.prerequisite_quest_id is not None:
            done_hq = (
                uow.db.execute(
                    select(HunterQuest.id).where(
                        HunterQuest.hunter_id == hq.hunter_id,
                        HunterQuest.quest_id == quest.prerequisite_quest_id,
                        HunterQuest.status.in_(
                            [QuestStatus.REWARDED, QuestStatus.ARCHIVED]
                        ),
                    )
                )
                .scalars()
                .first()
            )
            done_hist = (
                uow.db.execute(
                    select(QuestHistory.id).where(
                        QuestHistory.hunter_id == hq.hunter_id,
                        QuestHistory.quest_id == quest.prerequisite_quest_id,
                        QuestHistory.status.in_(
                            [QuestStatus.REWARDED, QuestStatus.ARCHIVED]
                        ),
                    )
                )
                .scalars()
                .first()
            )
            if done_hq is None and done_hist is None:
                raise QuestDomainException(
                    "Prerequisite quest must be completed and claimed first."
                )

    def _initialize_objectives(self, uow: AbstractUnitOfWork, hq: HunterQuest) -> None:
        quest = hq.quest
        if quest is None or not quest.conditions:
            return
        existing_cond_ids = {
            obj.condition_id for obj in (hq.objectives or []) if obj.condition_id is not None
        }
        created_any = False
        for cond in quest.conditions:
            if not cond.objective_type or cond.id in existing_cond_ids:
                continue
            target_key = None
            if cond.metadata_json and isinstance(cond.metadata_json, dict):
                raw_key = cond.metadata_json.get("target_key")
                if raw_key:
                    target_key = str(raw_key)[:100]
            uow.db.add(
                HunterQuestObjective(
                    hunter_quest_id=hq.id,
                    condition_id=cond.id,
                    objective_type=cond.objective_type,
                    target_key=target_key,
                    description=f"{cond.metric} {cond.operator} {cond.target_value} {cond.unit}".strip()[:200],
                    current_value=0,
                    target_value=max(1, cond.target_value),
                    is_completed=False,
                )
            )
            created_any = True
        if created_any:
            uow.db.flush()
            uow.db.refresh(hq, ["objectives"])

    def accept_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """
        Transition: AVAILABLE -> ACCEPTED (validating prerequisites, level, and initializing objectives)
        """
        hq = self._get_and_validate(uow, hunter_quest_id)
        if hq.status != QuestStatus.AVAILABLE:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.ACCEPTED)

        self._check_prerequisites(uow, hq)

        now = datetime.now(timezone.utc)
        hq.status = QuestStatus.ACCEPTED
        hq.accepted_at = now
        hq.last_updated = now
        if hq.expires_at is None and hq.quest and hq.quest.duration_hours:
            from datetime import timedelta

            hq.expires_at = now + timedelta(hours=max(1, hq.quest.duration_hours))
        self.repository.save(uow, hq)
        self._initialize_objectives(uow, hq)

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

    def _execute_claim(
        self,
        uow: AbstractUnitOfWork,
        hunter_quest_id: uuid.UUID,
        allowed_statuses: List[QuestStatus],
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """Atomically lock, validate expiry, CAS transition, record QuestClaim + history, and grant rewards."""
        if isinstance(self.repository, SQLAlchemyHunterQuestLifecycleRepository):
            hq = self.repository.get_hunter_quest_for_update(uow, hunter_quest_id)
            if not hq:
                raise ValueError(f"Hunter quest with ID '{hunter_quest_id}' not found.")
        else:
            hq = self._get_and_validate(uow, hunter_quest_id)

        events: List[DomainEvent] = []
        now = datetime.now(timezone.utc)

        # Idempotent check: already claimed/rewarded/archived
        if hq.status in (QuestStatus.REWARDED, QuestStatus.ARCHIVED):
            return hq, events

        # Expiration check before payout — commit EXPIRED durably before raising
        expires_at = self._ensure_utc(hq.expires_at)
        if expires_at is not None and now > expires_at:
            res = uow.db.execute(
                update(HunterQuest)
                .where(
                    HunterQuest.id == hq.id,
                    HunterQuest.status.in_(allowed_statuses),
                )
                .values(status=QuestStatus.EXPIRED, last_updated=now)
            )
            if int(res.rowcount or 0) == 1:  # type: ignore[attr-defined]
                uow.collect_event(
                    QuestExpiredEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
                )
            uow.commit()
            hq.status = QuestStatus.EXPIRED
            raise QuestExpired()

        if hq.status not in allowed_statuses:
            raise InvalidQuestStateTransition(hq.status, QuestStatus.REWARDED)

        # Ensure all per-objective records are complete when multi-objective mode is active
        if hq.objectives and any(not obj.is_completed for obj in hq.objectives):
            raise QuestVerificationFailed("Not all quest objectives are completed.")

        # Atomic CAS status transition prevents concurrent double payout on BOTH SQLite & PG
        cas_res = uow.db.execute(
            update(HunterQuest)
            .where(
                HunterQuest.id == hq.id,
                HunterQuest.status.in_(allowed_statuses),
            )
            .values(
                status=QuestStatus.REWARDED,
                completed_at=hq.completed_at or now,
                claimed_at=now,
                last_updated=now,
            )
        )
        if int(cas_res.rowcount or 0) != 1:  # type: ignore[attr-defined]
            uow.db.refresh(hq)
            if hq.status in (QuestStatus.REWARDED, QuestStatus.ARCHIVED):
                return hq, events
            raise InvalidQuestStateTransition(hq.status, QuestStatus.REWARDED)

        # Extract rewards snapshot
        rewards_data: List[Dict[str, Any]] = []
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

        # DB-enforced unique claim record inside the same transaction
        claim = QuestClaim(
            hunter_quest_id=hq.id,
            hunter_id=hq.hunter_id,
            quest_id=hq.quest_id,
            xp_earned=xp_earned,
            gold_earned=gold_earned,
            reward_snapshot=rewards_data,
            claimed_at=now,
        )
        try:
            with uow.db.begin_nested():
                uow.db.add(claim)
                uow.db.flush()
        except IntegrityError:
            uow.db.refresh(hq)
            return hq, events

        # Grant rewards atomically inside the SAME transaction (no nested commit!)
        from app.engines.reward_engine import RewardCommand, RewardEngine, RewardSource

        commands = [
            RewardCommand(
                reward_type=r.reward_type,
                value=r.value,
                metadata=r.metadata_json or {},
            )
            for r in (hq.quest.rewards if hq.quest and hq.quest.rewards else [])
        ]
        if commands:
            reward_res = RewardEngine().grant_rewards(
                db=uow.db,
                user_id=hq.hunter_id,
                commands=commands,
                source=RewardSource.QUEST,
                quest_id=hq.quest_id,
                hunter_quest_id=hq.id,
                manage_transaction=False,
            )
            events.extend(reward_res.events)

        # Persist QuestHistory atomically alongside claim
        accepted_at = self._ensure_utc(hq.accepted_at)
        elapsed_seconds = (
            max(0, int((now - accepted_at).total_seconds())) if accepted_at else None
        )
        uow.db.add(
            QuestHistory(
                hunter_id=hq.hunter_id,
                quest_id=hq.quest_id,
                status=QuestStatus.REWARDED,
                xp_earned=xp_earned,
                gold_earned=gold_earned,
                completion_time_seconds=elapsed_seconds,
                reward_snapshot=rewards_data,
                completed_at=now,
            )
        )
        uow.db.flush()
        uow.db.refresh(hq)

        events.append(
            QuestRewardedEvent(
                user_id=hq.hunter_id,
                quest_id=hq.quest_id,
                data={
                    "hunter_quest_id": str(hq.id),
                    "xp_earned": xp_earned,
                    "gold_earned": gold_earned,
                    "rewards_snapshot": rewards_data,
                },
            )
        )
        return hq, events

    def reward_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """Legacy Release 1 transition: VERIFIED -> REWARDED (atomic & idempotent)."""
        return self._execute_claim(uow, hunter_quest_id, [QuestStatus.VERIFIED])

    def claim_quest(
        self, uow: AbstractUnitOfWork, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, List[DomainEvent]]:
        """Claim rewards atomically from COMPLETED or VERIFIED state."""
        return self._execute_claim(
            uow, hunter_quest_id, [QuestStatus.COMPLETED, QuestStatus.VERIFIED]
        )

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
        """Transition past-due active quests to EXPIRED atomically; emit event only when expired."""
        hq = self._get_and_validate(uow, hunter_quest_id)
        events: List[DomainEvent] = []

        active_states = [
            QuestStatus.AVAILABLE,
            QuestStatus.ACCEPTED,
            QuestStatus.IN_PROGRESS,
            QuestStatus.COMPLETED,
            QuestStatus.VERIFIED,
        ]
        if hq.status not in active_states:
            return hq, events

        expires_at = self._ensure_utc(hq.expires_at)
        now = datetime.now(timezone.utc)
        if expires_at is not None and now > expires_at:
            res = uow.db.execute(
                update(HunterQuest)
                .where(
                    HunterQuest.id == hq.id,
                    HunterQuest.status.in_(active_states),
                )
                .values(status=QuestStatus.EXPIRED, last_updated=now)
            )
            if int(res.rowcount or 0) == 1:  # type: ignore[attr-defined]
                uow.db.refresh(hq)
                events.append(
                    QuestExpiredEvent(user_id=hq.hunter_id, quest_id=hq.quest_id)
                )
        return hq, events

    def expire_due_quests(
        self,
        uow: AbstractUnitOfWork,
        now: Optional[datetime] = None,
        limit: int = 100,
    ) -> int:
        """Batch-expire past-due active quests idempotently for scheduler execution."""
        current_time = now or datetime.now(timezone.utc)
        active_states = [
            QuestStatus.AVAILABLE,
            QuestStatus.ACCEPTED,
            QuestStatus.IN_PROGRESS,
            QuestStatus.COMPLETED,
            QuestStatus.VERIFIED,
        ]
        expired_count = 0
        with uow:
            due_ids = list(
                uow.db.execute(
                    select(HunterQuest.id)
                    .where(
                        HunterQuest.status.in_(active_states),
                        HunterQuest.expires_at.is_not(None),
                        HunterQuest.expires_at <= current_time,
                    )
                    .order_by(HunterQuest.expires_at.asc(), HunterQuest.id.asc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            for hq_id in due_ids:
                res = uow.db.execute(
                    update(HunterQuest)
                    .where(
                        HunterQuest.id == hq_id,
                        HunterQuest.status.in_(active_states),
                    )
                    .values(status=QuestStatus.EXPIRED, last_updated=current_time)
                )
                if int(res.rowcount or 0) == 1:  # type: ignore[attr-defined]
                    expired_count += 1
                    hq = uow.db.get(HunterQuest, hq_id)
                    if hq is not None:
                        uow.collect_event(
                            QuestExpiredEvent(
                                user_id=hq.hunter_id, quest_id=hq.quest_id
                            )
                        )
        return expired_count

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
