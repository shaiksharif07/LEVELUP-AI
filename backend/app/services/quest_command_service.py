import uuid
from typing import List, Tuple

from app.core.events.event_bus import event_bus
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

    def reward_quest(
        self, uow: AbstractUnitOfWork, hunter_id: uuid.UUID, hunter_quest_id: uuid.UUID
    ) -> Tuple[HunterQuest, dict]:
        with uow:
            hq = self.hunter_quest_repository.get_by_id(uow, hunter_quest_id)
            if not hq or hq.hunter_id != hunter_id:
                raise ValueError("Quest not found")
            hq, events = self.lifecycle_engine.reward_quest(uow, hunter_quest_id)

            # Build reward summary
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

            rewards_data = {
                "xp_gained": xp_gained,
                "gold_gained": gold_gained,
                "level_up": level_up,
                "new_level": new_level,
                "stat_points_gained": 5 if level_up else 0,
            }

        # Outside transaction boundary: Publish events post-commit
        for event in events:
            event_bus.publish(uow.db, event)

        return hq, rewards_data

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
