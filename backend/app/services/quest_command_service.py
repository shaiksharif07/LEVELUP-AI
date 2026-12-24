import uuid
from typing import List, Tuple

from app.core.events.event_bus import event_bus
from app.core.exceptions import ForbiddenException
from app.core.unit_of_work import AbstractUnitOfWork
from app.engines.quest_generation_engine import QuestGenerationEngine
from app.engines.quest_lifecycle_engine import QuestLifecycleEngine
from app.engines.reward_engine import RewardEngine
from app.models.quest import HunterQuest, QuestFrequency
from app.repositories.hunter_quest_repository import HunterQuestRepository
from app.repositories.quest_template_repository import QuestTemplateRepository


class QuestCommandService:
    def __init__(
        self,
        hunter_quest_repository: HunterQuestRepository,
        quest_template_repository: QuestTemplateRepository,
        generation_engine: QuestGenerationEngine,
        lifecycle_engine: QuestLifecycleEngine,
        reward_engine: RewardEngine,
    ):
        self.hunter_quest_repository = hunter_quest_repository
        self.quest_template_repository = quest_template_repository
        self.generation_engine = generation_engine
        self.lifecycle_engine = lifecycle_engine
        self.reward_engine = reward_engine

    def generate_quests(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID
    ) -> List[HunterQuest]:
        with uow:
            quests = self.generation_engine.generate_quests_for_hunter(
                uow.db, hunter_id, QuestFrequency.DAILY
            )
            return quests

    def accept_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> HunterQuest:
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            hq, events = self.lifecycle_engine.accept_quest(uow, hunter_quest_id)
        # Outside transaction boundary: Publish events post-commit
        for event in events:
            event_bus.publish(uow.db, event)
        return hq

    def start_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> HunterQuest:
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            hq, events = self.lifecycle_engine.start_quest(uow, hunter_quest_id)
        # Outside transaction boundary: Publish events post-commit
        for event in events:
            event_bus.publish(uow.db, event)
        return hq

    def update_progress(
        self,
        uow: AbstractUnitOfWork,
        hunter_id: uuid.UUID,
        hunter_quest_id: uuid.UUID,
        increment: int,
    ) -> HunterQuest:
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            # Block client-driven progress spoofing on server-authoritative objective quests (GAP-03)
            has_server_objectives = bool(getattr(hq, "objectives", None)) or bool(
                hq.quest
                and any(
                    getattr(cond, "objective_type", None) is not None
                    for cond in (hq.quest.conditions or [])
                )
            )
            if has_server_objectives:
                raise ForbiddenException(
                    "Quest progress is server-authoritative and cannot be incremented directly by clients.",
                    code="QUEST_PROGRESS_SERVER_AUTHORITATIVE",
                )
            hq, events = self.lifecycle_engine.update_progress(
                uow, hunter_quest_id, increment
            )
        # Outside transaction boundary: Publish events post-commit
        for event in events:
            event_bus.publish(uow.db, event)
        return hq

    def verify_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> HunterQuest:
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            hq, events = self.lifecycle_engine.verify_quest(uow, hunter_quest_id)
        # Outside transaction boundary: Publish events post-commit
        for event in events:
            event_bus.publish(uow.db, event)
        return hq

    def _build_reward_summary(self, hq: HunterQuest) -> dict:
        xp_gained = 0
        gold_gained = 0
        if hq.quest and hq.quest.rewards:
            for r in hq.quest.rewards:
                if r.reward_type == "xp":
                    xp_gained += r.value
                elif r.reward_type == "gold":
                    gold_gained += r.value

        profile = hq.user.profile if hq.user else None
        level_up = False
        new_level = 1
        if profile:
            new_level = profile.level
            level_up = profile.xp < xp_gained

        return {
            "xp_gained": xp_gained,
            "gold_gained": gold_gained,
            "level_up": level_up,
            "new_level": new_level,
            "stat_points_gained": 5 if level_up else 0,
        }

    def reward_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, dict]:
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            hq, events = self.lifecycle_engine.reward_quest(uow, hunter_quest_id)
            rewards_data = self._build_reward_summary(hq)
            uow.collect_events(events)
        return hq, rewards_data

    def claim_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, dict]:
        """Atomically claim rewards for a COMPLETED or VERIFIED quest (idempotent)."""
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            hq, events = self.lifecycle_engine.claim_quest(uow, hunter_quest_id)
            rewards_data = self._build_reward_summary(hq)
            uow.collect_events(events)
        return hq, rewards_data

    def repeat_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> HunterQuest:
        """Reset a completed/rewarded repeatable quest once its cooldown has elapsed."""
        from datetime import datetime, timedelta, timezone

        from app.engines.quest_lifecycle_engine import QuestDomainException
        from app.models.quest import HunterQuestObjective, QuestStatus

        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            if hq.quest is None or not hq.quest.is_repeatable:
                raise QuestDomainException("This quest is not repeatable.")
            if hq.status not in (
                QuestStatus.REWARDED,
                QuestStatus.ARCHIVED,
                QuestStatus.EXPIRED,
                QuestStatus.FAILED,
            ):
                raise QuestDomainException(
                    "Repeatable quest must be finished before restarting."
                )

            now = datetime.now(timezone.utc)
            if hq.quest.repeat_cooldown_hours and hq.claimed_at is not None:
                claimed = (
                    hq.claimed_at.replace(tzinfo=timezone.utc)
                    if hq.claimed_at.tzinfo is None
                    else hq.claimed_at
                )
                ready_at = claimed + timedelta(hours=hq.quest.repeat_cooldown_hours)
                if now < ready_at:
                    raise QuestDomainException(
                        "Repeatable quest is still on cooldown."
                    )

            new_hq = HunterQuest(
                hunter_id=hunter_id,
                quest_id=hq.quest_id,
                status=QuestStatus.ACCEPTED,
                current_progress=0,
                target_progress=hq.target_progress,
                completion_percentage=0.0,
                accepted_at=now,
                expires_at=(
                    now + timedelta(hours=max(1, hq.quest.duration_hours))
                    if hq.quest.duration_hours
                    else None
                ),
                repeat_count=(hq.repeat_count or 0) + 1,
            )
            uow.db.add(new_hq)
            uow.db.flush()
            for cond in hq.quest.conditions:
                if not cond.objective_type:
                    continue
                target_key = None
                if cond.metadata_json and isinstance(cond.metadata_json, dict):
                    raw_key = cond.metadata_json.get("target_key")
                    if raw_key:
                        target_key = str(raw_key)[:100]
                uow.db.add(
                    HunterQuestObjective(
                        hunter_quest_id=new_hq.id,
                        condition_id=cond.id,
                        objective_type=cond.objective_type,
                        target_key=target_key,
                        description=f"{cond.metric} {cond.operator} {cond.target_value} {cond.unit}".strip()[:200],
                        current_value=0,
                        target_value=max(1, cond.target_value),
                        is_completed=False,
                    )
                )
            uow.db.flush()
            uow.db.refresh(new_hq)
            return new_hq

    def archive_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> HunterQuest:
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            hq, events = self.lifecycle_engine.archive_quest(uow, hunter_quest_id)
        # Outside transaction boundary: Publish events post-commit
        for event in events:
            event_bus.publish(uow.db, event)
        return hq
