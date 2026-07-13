import uuid
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone, date
from typing import Any, Dict, List, Optional, Protocol

from sqlalchemy import select, and_, func
from sqlalchemy.orm import Session

from app.models.quest import (
    QuestTemplate,
    Quest,
    QuestCondition,
    QuestReward,
    HunterQuest,
    QuestFrequency,
    QuestDomain,
    QuestClassification,
    QuestDifficulty,
    QuestStatus,
    QuestSource,
    RewardType,
)
from app.models.user import Profile
from app.core.events import event_bus, QuestGeneratedEvent

logger = logging.getLogger(__name__)


# =====================================================================
# 1. REPOSITORY INTERFACES
# =====================================================================

class ProfileRepository(ABC):
    @abstractmethod
    def get_profile(self, db: Session, user_id: uuid.UUID) -> Optional[Profile]:
        pass


class QuestTemplateRepository(ABC):
    @abstractmethod
    def get_active_templates(
        self, db: Session, frequency: QuestFrequency
    ) -> List[QuestTemplate]:
        pass


class HunterQuestRepository(ABC):
    @abstractmethod
    def get_active_hunter_quests(
        self, db: Session, hunter_id: uuid.UUID, frequency: QuestFrequency
    ) -> List[HunterQuest]:
        pass

    @abstractmethod
    def has_generated_today(
        self, db: Session, hunter_id: uuid.UUID, frequency: QuestFrequency
    ) -> bool:
        pass


class QuestRepository(ABC):
    @abstractmethod
    def create_quest(self, db: Session, quest: Quest) -> Quest:
        pass

    @abstractmethod
    def create_hunter_quest(self, db: Session, hunter_quest: HunterQuest) -> HunterQuest:
        pass


# =====================================================================
# 2. CONCRETE REPOSITORIES IMPLEMENTATIONS
# =====================================================================

class SQLAlchemyProfileRepository(ProfileRepository):
    def get_profile(self, db: Session, user_id: uuid.UUID) -> Optional[Profile]:
        return db.get(Profile, user_id)


class SQLAlchemyQuestTemplateRepository(QuestTemplateRepository):
    def get_active_templates(
        self, db: Session, frequency: QuestFrequency
    ) -> List[QuestTemplate]:
        stmt = select(QuestTemplate).where(
            QuestTemplate.frequency == frequency,
            QuestTemplate.is_active == True,
            QuestTemplate.deleted_at == None
        )
        return list(db.execute(stmt).scalars().all())


class SQLAlchemyHunterQuestRepository(HunterQuestRepository):
    def get_active_hunter_quests(
        self, db: Session, hunter_id: uuid.UUID, frequency: QuestFrequency
    ) -> List[HunterQuest]:
        stmt = (
            select(HunterQuest)
            .join(Quest, HunterQuest.quest_id == Quest.id)
            .where(
                HunterQuest.hunter_id == hunter_id,
                Quest.frequency == frequency,
                HunterQuest.status.in_([QuestStatus.ACCEPTED, QuestStatus.IN_PROGRESS])
            )
        )
        return list(db.execute(stmt).scalars().all())

    def has_generated_today(
        self, db: Session, hunter_id: uuid.UUID, frequency: QuestFrequency
    ) -> bool:
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = (
            select(func.count(HunterQuest.id))
            .join(Quest, HunterQuest.quest_id == Quest.id)
            .where(
                HunterQuest.hunter_id == hunter_id,
                Quest.frequency == frequency,
                HunterQuest.accepted_at >= today_start
            )
        )
        count = db.execute(stmt).scalar()
        return int(count) > 0 if count else False


class SQLAlchemyQuestRepository(QuestRepository):
    def create_quest(self, db: Session, quest: Quest) -> Quest:
        db.add(quest)
        db.flush()
        return quest

    def create_hunter_quest(self, db: Session, hunter_quest: HunterQuest) -> HunterQuest:
        db.add(hunter_quest)
        db.flush()
        return hunter_quest


# =====================================================================
# 3. DOMAIN COMPONENT interfaces
# =====================================================================

class DifficultyProvider(ABC):
    @abstractmethod
    def get_target_difficulty_score(self, profile: Profile) -> int:
        pass


class RuleBasedDifficultyProvider(DifficultyProvider):
    """
    MVP Difficulty calculations: Scales target score incrementally from level
    but allows room for adaptive indicators in later versions.
    """
    def get_target_difficulty_score(self, profile: Profile) -> int:
        # Base difficulty calculation
        score = 10 + (profile.level * 2)
        return min(score, 100)


class RewardCalculator(ABC):
    @abstractmethod
    def calculate_scaled_reward(
        self, base_value: int, hunter_level: int, streak_multiplier: float
    ) -> int:
        pass


class HunterRewardCalculator(RewardCalculator):
    """
    Scales rewards by level and streak multiplier.
    """
    def calculate_scaled_reward(
        self, base_value: int, hunter_level: int, streak_multiplier: float
    ) -> int:
        scale = 1.0 + ((hunter_level - 1) * 0.1)
        return int(base_value * scale * streak_multiplier)


class QuestSelectionPolicy(ABC):
    @abstractmethod
    def select_templates(
        self, templates: List[QuestTemplate], target_difficulty_score: int, active_quests: List[HunterQuest]
    ) -> List[QuestTemplate]:
        pass


class BalancedQuestSelectionPolicy(QuestSelectionPolicy):
    """
    Selects active templates closest to target difficulty.
    Excludes templates that are currently active for the hunter to avoid duplicates.
    """
    def select_templates(
        self, templates: List[QuestTemplate], target_difficulty_score: int, active_quests: List[HunterQuest]
    ) -> List[QuestTemplate]:
        # Extract active template IDs
        active_template_ids = {q.quest.template_id for q in active_quests if q.quest and q.quest.template_id}
        
        eligible = [t for t in templates if t.id not in active_template_ids]
        if not eligible:
            return []

        # Sort templates by proximity to target difficulty score
        eligible.sort(key=lambda t: abs(t.difficulty_score - target_difficulty_score))
        
        # Returns up to 3 quests matching the policy
        return eligible[:3]


# =====================================================================
# 4. QUEST STRATEGIES
# =====================================================================

class QuestGenerationStrategy(ABC):
    @abstractmethod
    def generate(
        self,
        db: Session,
        profile: Profile,
        difficulty_score: int,
        streak_multiplier: float,
        templates: List[QuestTemplate],
        active_quests: List[HunterQuest],
        quest_repo: QuestRepository,
    ) -> List[HunterQuest]:
        pass


class BaseQuestStrategy(QuestGenerationStrategy):
    """
    Abstract base strategy that handles shared creation logic.
    """
    def __init__(self, reward_calculator: RewardCalculator, selection_policy: QuestSelectionPolicy):
        self.reward_calculator = reward_calculator
        self.selection_policy = selection_policy

    def create_hunter_quest_record(
        self,
        db: Session,
        profile: Profile,
        template: QuestTemplate,
        streak_multiplier: float,
        quest_repo: QuestRepository,
        expires_at: Optional[datetime] = None,
    ) -> HunterQuest:
        # 1. Create target quest definition from template
        quest = Quest(
            template_id=template.id,
            title=template.title,
            description=template.description,
            frequency=template.frequency,
            domain=template.domain,
            classification=template.classification,
            difficulty=template.difficulty,
            difficulty_score=template.difficulty_score,
            quest_source=QuestSource.TEMPLATE,
            generated_by="QuestGenerationEngine",
            generated_at=datetime.now(timezone.utc),
        )
        quest_repo.create_quest(db, quest)

        # 2. Replicate rewards with scaling factor
        # For MVP we default base rewards as Gold = 50, XP = 100 if none configured.
        # Here we scale base template reward details. In Phase 4.1 templates hold base rewards.
        # Since templates have base rewards, we scale them. If empty we seed a default reward.
        # Let's check template rewards:
        # Since this runs inside transactional boundaries, we append rewards:
        scaled_xp = self.reward_calculator.calculate_scaled_reward(100, profile.level, streak_multiplier)
        scaled_gold = self.reward_calculator.calculate_scaled_reward(50, profile.level, 1.0) # Gold doesn't scale with streak

        reward_xp = QuestReward(
            quest_id=quest.id,
            reward_type=RewardType.XP,
            value=scaled_xp,
            metadata_json={"description": "Standard Quest XP"},
        )
        reward_gold = QuestReward(
            quest_id=quest.id,
            reward_type=RewardType.GOLD,
            value=scaled_gold,
            metadata_json={"description": "Standard Quest Gold"},
        )
        db.add(reward_xp)
        db.add(reward_gold)

        # 3. Create placeholder conditions (e.g. Activity complete condition)
        # We can map standard templates. If template description contains pushups:
        metric_name = "pushups" if "pushups" in template.title.lower() else "activity_completed"
        cond = QuestCondition(
            quest_id=quest.id,
            condition_type="activity_count",
            metric=metric_name,
            operator=">=",
            target_value=1,
            unit="times",
            metadata_json={"description": f"Perform {metric_name}"},
        )
        db.add(cond)
        db.flush()

        # 4. Instantiate assigned HunterQuest
        hunter_quest = HunterQuest(
            hunter_id=profile.user_id,
            quest_id=quest.id,
            status=QuestStatus.ACCEPTED,
            current_progress=0,
            target_progress=1,
            completion_percentage=0.0,
            accepted_at=datetime.now(timezone.utc),
            expires_at=expires_at,
            last_updated=datetime.now(timezone.utc),
        )
        quest_repo.create_hunter_quest(db, hunter_quest)

        # 5. Publish QUEST_GENERATED Event
        event = QuestGeneratedEvent(
            user_id=profile.user_id,
            quest_id=quest.id,
            template_id=template.id,
            frequency=template.frequency.value,
            metadata={
                "difficulty_score": template.difficulty_score,
                "selection_policy": "balanced",
                "reward_multiplier": streak_multiplier,
            },
        )
        event_bus.publish(db, event)

        return hunter_quest


class DailyQuestStrategy(BaseQuestStrategy):
    def generate(
        self,
        db: Session,
        profile: Profile,
        difficulty_score: int,
        streak_multiplier: float,
        templates: List[QuestTemplate],
        active_quests: List[HunterQuest],
        quest_repo: QuestRepository,
    ) -> List[HunterQuest]:
        selected = self.selection_policy.select_templates(templates, difficulty_score, active_quests)
        
        # Daily quests expire at the end of the day (23:59:59 UTC)
        today_end = datetime.now(timezone.utc).replace(hour=23, minute=59, second=59, microsecond=999999)
        
        results = []
        for template in selected:
            hq = self.create_hunter_quest_record(
                db=db,
                profile=profile,
                template=template,
                streak_multiplier=streak_multiplier,
                quest_repo=quest_repo,
                expires_at=today_end,
            )
            results.append(hq)
        return results


class WeeklyQuestStrategy(BaseQuestStrategy):
    def generate(
        self,
        db: Session,
        profile: Profile,
        difficulty_score: int,
        streak_multiplier: float,
        templates: List[QuestTemplate],
        active_quests: List[HunterQuest],
        quest_repo: QuestRepository,
    ) -> List[HunterQuest]:
        selected = self.selection_policy.select_templates(templates, difficulty_score, active_quests)
        
        # Weekly quests expire in 7 days
        expires_at = datetime.now(timezone.utc) + timedelta(days=7) if 'timedelta' in globals() else datetime.now(timezone.utc)
        from datetime import timedelta
        expires_at = datetime.now(timezone.utc) + timedelta(days=7)
        
        results = []
        for template in selected:
            hq = self.create_hunter_quest_record(
                db=db,
                profile=profile,
                template=template,
                streak_multiplier=1.0,  # Streak doesn't boost weekly multiplier
                quest_repo=quest_repo,
                expires_at=expires_at,
            )
            results.append(hq)
        return results


class MonthlyQuestStrategy(BaseQuestStrategy):
    def generate(
        self,
        db: Session,
        profile: Profile,
        difficulty_score: int,
        streak_multiplier: float,
        templates: List[QuestTemplate],
        active_quests: List[HunterQuest],
        quest_repo: QuestRepository,
    ) -> List[HunterQuest]:
        selected = self.selection_policy.select_templates(templates, difficulty_score, active_quests)
        
        # Monthly quests expire in 30 days
        from datetime import timedelta
        expires_at = datetime.now(timezone.utc) + timedelta(days=30)
        
        results = []
        for template in selected:
            hq = self.create_hunter_quest_record(
                db=db,
                profile=profile,
                template=template,
                streak_multiplier=1.0,
                quest_repo=quest_repo,
                expires_at=expires_at,
            )
            results.append(hq)
        return results


# =====================================================================
# 5. GENERATION ENGINE ORCHESTRATOR
# =====================================================================

class QuestGenerationEngine:
    """
    Orchestration Engine for generating personalized and scaled hunter quests.
    Uses concrete strategies for frequency cycles and validates idempotency rules.
    """

    def __init__(
        self,
        profile_repo: ProfileRepository = SQLAlchemyProfileRepository(),
        template_repo: QuestTemplateRepository = SQLAlchemyQuestTemplateRepository(),
        hunter_quest_repo: HunterQuestRepository = SQLAlchemyHunterQuestRepository(),
        quest_repo: QuestRepository = SQLAlchemyQuestRepository(),
        difficulty_provider: DifficultyProvider = RuleBasedDifficultyProvider(),
        reward_calculator: RewardCalculator = HunterRewardCalculator(),
        selection_policy: QuestSelectionPolicy = BalancedQuestSelectionPolicy(),
    ):
        self.profile_repo = profile_repo
        self.template_repo = template_repo
        self.hunter_quest_repo = hunter_quest_repo
        self.quest_repo = quest_repo
        self.difficulty_provider = difficulty_provider
        
        # Map strategies
        self.strategies = {
            QuestFrequency.DAILY: DailyQuestStrategy(reward_calculator, selection_policy),
            QuestFrequency.WEEKLY: WeeklyQuestStrategy(reward_calculator, selection_policy),
            QuestFrequency.MONTHLY: MonthlyQuestStrategy(reward_calculator, selection_policy),
        }

    def generate_quests_for_hunter(
        self, db: Session, hunter_id: uuid.UUID, frequency: QuestFrequency
    ) -> List[HunterQuest]:
        """
        Generates and assigns a list of quests to the hunter.
        Validates idempotency to prevent duplicate runs on the same calendar day.
        """
        # 1. Retrieve profile
        profile = self.profile_repo.get_profile(db, hunter_id)
        if not profile:
            raise ValueError("Hunter profile not found.")

        # 2. Idempotency Check: Don't regenerate if already assigned today
        if self.hunter_quest_repo.has_generated_today(db, hunter_id, frequency):
            logger.info(f"Quests for hunter {hunter_id} and frequency '{frequency.value}' already generated today. Skipping.")
            return self.hunter_quest_repo.get_active_hunter_quests(db, hunter_id, frequency)

        # 3. Retrieve eligible active templates
        templates = self.template_repo.get_active_templates(db, frequency)
        if not templates:
            logger.warning(f"No active templates found for frequency: {frequency.value}")
            return []

        # 4. Resolve parameters via providers
        difficulty_score = self.difficulty_provider.get_target_difficulty_score(profile)
        streak_multiplier = 1.2 if profile.streak >= 3 else 1.0

        # Fetch active quests to prevent duplicate assignments
        active_quests = self.hunter_quest_repo.get_active_hunter_quests(db, hunter_id, frequency)

        # 5. Fetch Strategy and execute inside database transaction boundary
        strategy = self.strategies.get(frequency)
        if not strategy:
            raise ValueError(f"No strategy mapped for frequency '{frequency.value}'")

        generated_quests = strategy.generate(
            db=db,
            profile=profile,
            difficulty_score=difficulty_score,
            streak_multiplier=streak_multiplier,
            templates=templates,
            active_quests=active_quests,
            quest_repo=self.quest_repo,
        )

        return generated_quests
