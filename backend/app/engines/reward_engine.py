import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.events import EventType, event_bus
from app.core.events.base_event import (
    ArtifactGrantedEvent,
    DomainEvent,
    GoldGrantedEvent,
    ItemGrantedEvent,
    RewardGrantedEvent,
    TitleGrantedEvent,
    XPGrantedEvent,
)
from app.engines.level_engine import process_level_up
from app.engines.xp_engine import record_xp
from app.models.quest import HunterQuest, QuestStatus, RewardType
from app.models.user import (
    HunterTimeline,
    InventoryItem,
    ItemType,
    Profile,
    TimelineEventType,
)

logger = logging.getLogger(__name__)


# =====================================================================
# CUSTOM EXCEPTIONS
# =====================================================================
class RewardException(Exception):
    """Base exception for all Reward Engine exceptions."""

    pass


class InvalidRewardException(RewardException):
    """Raised when a reward validation check fails."""

    pass


class DuplicateRewardException(RewardException):
    """Raised when a duplicate reward attempt is detected."""

    pass


# =====================================================================
# ENUMS & VALUE OBJECTS
# =====================================================================
class RewardSource(str, Enum):
    QUEST = "quest"
    ACHIEVEMENT = "achievement"
    DAILY_LOGIN = "daily_login"
    ADMIN = "admin"
    EVENT = "event"
    REFERRAL = "referral"
    AI_COACH = "ai_coach"
    DUNGEON = "dungeon"


@dataclass
class RewardCommand:
    reward_type: RewardType
    value: int
    metadata: Dict[str, Any] = field(default_factory=dict)
    version: int = 1


@dataclass
class RewardSummary:
    xp_granted: int = 0
    gold_granted: int = 0
    items_granted: List[str] = field(default_factory=list)
    titles_granted: List[str] = field(default_factory=list)
    artifacts_granted: List[str] = field(default_factory=list)
    attributes_granted: Dict[str, int] = field(default_factory=dict)


@dataclass
class RewardResult:
    success: bool
    rewards: List[RewardCommand] = field(default_factory=list)
    events: List[Any] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    inventory_changes: List[dict] = field(default_factory=list)
    timeline_entries: List[dict] = field(default_factory=list)
    summary: RewardSummary = field(default_factory=RewardSummary)


@dataclass
class RewardHandlerContext:
    db: Session
    user_id: uuid.UUID
    source: RewardSource
    result: RewardResult
    quest_id: Optional[uuid.UUID] = None
    hunter_quest_id: Optional[uuid.UUID] = None
    correlation_id: uuid.UUID = field(default_factory=uuid.uuid4)
    reward_batch_id: uuid.UUID = field(default_factory=uuid.uuid4)


# =====================================================================
# HELPER FUNCTIONS (Preserving previous APIs)
# =====================================================================
def award_gold(
    db: Session,
    user_id: uuid.UUID,
    amount: int,
    *,
    reason: str = "reward_engine",
    reference_type: Optional[str] = None,
    reference_id: Optional[str] = None,
    idempotency_key: Optional[str] = None,
) -> None:
    """Credit gold through the centralized EconomyService inside the caller's session/transaction."""
    if amount <= 0:
        return
    profile = db.get(Profile, user_id)
    if profile is None:
        return

    from app.core.unit_of_work import SQLAlchemyUnitOfWork
    from app.services.economy_service import EconomyService

    EconomyService().credit_gold(
        uow=SQLAlchemyUnitOfWork(db),
        user_id=user_id,
        amount=amount,
        reason=reason,
        reference_type=reference_type,
        reference_id=reference_id,
        idempotency_key=idempotency_key,
        manage_uow=False,
    )
    # Expire only gold so in-session callers reading profile.gold immediately see the updated balance
    db.expire(profile, ["gold"])


def award_item(
    db: Session,
    user_id: uuid.UUID,
    item_name: str,
    item_type: ItemType,
    rarity: str = "Common",
    power_bonus: int = 0,
    quantity: int = 1,
) -> InventoryItem:
    stmt = select(InventoryItem).where(
        InventoryItem.user_id == user_id,
        InventoryItem.item_name == item_name,
        InventoryItem.item_type == item_type,
    )
    existing_item = db.execute(stmt).scalar_one_or_none()

    if existing_item:
        if item_type in (ItemType.TITLE, ItemType.ARTIFACT):
            return existing_item
        existing_item.quantity += quantity
        db.add(existing_item)
        db.flush()
        return existing_item

    new_item = InventoryItem(
        user_id=user_id,
        item_name=item_name,
        item_type=item_type,
        rarity=rarity,
        power_bonus=power_bonus,
        quantity=quantity,
        is_equipped=False,
        acquired_at=datetime.now(timezone.utc),
    )
    db.add(new_item)
    db.flush()
    return new_item


# =====================================================================
# HANDLERS & REGISTRY
# =====================================================================
class RewardHandler(ABC):
    @abstractmethod
    def handle(self, ctx: RewardHandlerContext, command: RewardCommand) -> None:
        pass


class XPHandler(RewardHandler):
    def handle(self, ctx: RewardHandlerContext, command: RewardCommand) -> None:
        earned_xp = record_xp(
            db=ctx.db,
            user_id=ctx.user_id,
            source=ctx.source.value.capitalize(),
            amount=command.value,
        )
        lvl_result = process_level_up(db=ctx.db, user_id=ctx.user_id)

        ctx.result.summary.xp_granted += earned_xp

        xp_event = XPGrantedEvent(
            user_id=ctx.user_id,
            source=ctx.source.value,
            correlation_id=ctx.correlation_id,
            reward_batch_id=ctx.reward_batch_id,
            amount=earned_xp,
            quest_id=ctx.quest_id,
        )
        ctx.result.events.append(xp_event)

        if lvl_result["levelled_up"]:
            lvl_event = DomainEvent(
                event_type=EventType.LEVEL_UP,
                user_id=ctx.user_id,
                source="RewardEngine",
                data={
                    "old_level": lvl_result["old_level"],
                    "new_level": lvl_result["new_level"],
                },
            )
            ctx.result.events.append(lvl_event)


class GoldHandler(RewardHandler):
    def handle(self, ctx: RewardHandlerContext, command: RewardCommand) -> None:
        ref_type = "quest" if ctx.quest_id else "reward_batch"
        ref_id = str(ctx.hunter_quest_id or ctx.quest_id or ctx.reward_batch_id)
        if ctx.hunter_quest_id:
            idempotency_key = (
                f"quest_claim:{ctx.hunter_quest_id}:{ctx.result.summary.gold_granted}"
            )
        elif ctx.quest_id:
            idempotency_key = (
                f"quest_reward:{ctx.quest_id}:{ctx.result.summary.gold_granted}"
            )
        else:
            idempotency_key = (
                f"reward_batch:{ctx.reward_batch_id}:{ctx.result.summary.gold_granted}"
            )
        award_gold(
            db=ctx.db,
            user_id=ctx.user_id,
            amount=command.value,
            reason=ctx.source.value,
            reference_type=ref_type,
            reference_id=ref_id,
            idempotency_key=idempotency_key,
        )

        ctx.result.summary.gold_granted += command.value

        gold_event = GoldGrantedEvent(
            user_id=ctx.user_id,
            source=ctx.source.value,
            correlation_id=ctx.correlation_id,
            reward_batch_id=ctx.reward_batch_id,
            amount=command.value,
            quest_id=ctx.quest_id,
        )
        ctx.result.events.append(gold_event)


class ItemHandler(RewardHandler):
    def handle(self, ctx: RewardHandlerContext, command: RewardCommand) -> None:
        item_name = command.metadata["item_name"]
        item_type_str = command.metadata["item_type"]
        item_type = ItemType(item_type_str)
        rarity = command.metadata.get("rarity", "Common")
        power_bonus = command.metadata.get("power_bonus", 0)

        award_item(
            db=ctx.db,
            user_id=ctx.user_id,
            item_name=item_name,
            item_type=item_type,
            rarity=rarity,
            power_bonus=power_bonus,
            quantity=command.value,
        )

        ctx.result.summary.items_granted.append(item_name)
        ctx.result.inventory_changes.append(
            {
                "item_name": item_name,
                "item_type": item_type.value,
                "rarity": rarity,
                "power_bonus": power_bonus,
                "quantity": command.value,
            }
        )

        item_event = ItemGrantedEvent(
            user_id=ctx.user_id,
            source=ctx.source.value,
            correlation_id=ctx.correlation_id,
            reward_batch_id=ctx.reward_batch_id,
            item_name=item_name,
            item_type=item_type.value,
            quantity=command.value,
            quest_id=ctx.quest_id,
        )
        ctx.result.events.append(item_event)


class TitleHandler(RewardHandler):
    def handle(self, ctx: RewardHandlerContext, command: RewardCommand) -> None:
        title_name = command.metadata["title_name"]
        rarity = command.metadata.get("rarity", "Rare")
        power_bonus = command.metadata.get("power_bonus", 0)

        award_item(
            db=ctx.db,
            user_id=ctx.user_id,
            item_name=title_name,
            item_type=ItemType.TITLE,
            rarity=rarity,
            power_bonus=power_bonus,
            quantity=1,
        )

        ctx.result.summary.titles_granted.append(title_name)
        ctx.result.inventory_changes.append(
            {
                "item_name": title_name,
                "item_type": "title",
                "rarity": rarity,
                "power_bonus": power_bonus,
                "quantity": 1,
            }
        )

        title_event = TitleGrantedEvent(
            user_id=ctx.user_id,
            source=ctx.source.value,
            correlation_id=ctx.correlation_id,
            reward_batch_id=ctx.reward_batch_id,
            title_name=title_name,
            quest_id=ctx.quest_id,
        )
        ctx.result.events.append(title_event)


class ArtifactHandler(RewardHandler):
    def handle(self, ctx: RewardHandlerContext, command: RewardCommand) -> None:
        artifact_name = command.metadata["artifact_name"]
        rarity = command.metadata.get("rarity", "Epic")
        power_bonus = command.metadata.get("power_bonus", 0)

        award_item(
            db=ctx.db,
            user_id=ctx.user_id,
            item_name=artifact_name,
            item_type=ItemType.ARTIFACT,
            rarity=rarity,
            power_bonus=power_bonus,
            quantity=1,
        )

        ctx.result.summary.artifacts_granted.append(artifact_name)
        ctx.result.inventory_changes.append(
            {
                "item_name": artifact_name,
                "item_type": "artifact",
                "rarity": rarity,
                "power_bonus": power_bonus,
                "quantity": 1,
            }
        )

        art_event = ArtifactGrantedEvent(
            user_id=ctx.user_id,
            source=ctx.source.value,
            correlation_id=ctx.correlation_id,
            reward_batch_id=ctx.reward_batch_id,
            artifact_name=artifact_name,
            quest_id=ctx.quest_id,
        )
        ctx.result.events.append(art_event)


class AttributeHandler(RewardHandler):
    def handle(self, ctx: RewardHandlerContext, command: RewardCommand) -> None:
        profile = ctx.db.get(Profile, ctx.user_id)
        if profile:
            profile.stat_points += command.value
            ctx.db.add(profile)
            ctx.db.flush()

        ctx.result.summary.attributes_granted["stat_points"] = (
            ctx.result.summary.attributes_granted.get("stat_points", 0) + command.value
        )

        attr_event = DomainEvent(
            event_type=EventType.STATS_UPDATED,
            user_id=ctx.user_id,
            source="RewardEngine",
            data={"reason": f"Granted {command.value} stat points"},
        )
        ctx.result.events.append(attr_event)


class RewardRegistry:
    def __init__(self):
        self._handlers: Dict[RewardType, RewardHandler] = {}

    def register(self, reward_type: RewardType, handler: RewardHandler) -> None:
        self._handlers[reward_type] = handler

    def resolve(self, reward_type: RewardType) -> Optional[RewardHandler]:
        return self._handlers.get(reward_type)


reward_registry = RewardRegistry()
reward_registry.register(RewardType.XP, XPHandler())
reward_registry.register(RewardType.GOLD, GoldHandler())
reward_registry.register(RewardType.ITEM, ItemHandler())
reward_registry.register(RewardType.TITLE, TitleHandler())
reward_registry.register(RewardType.ARTIFACT, ArtifactHandler())
reward_registry.register(RewardType.STAT_POINTS, AttributeHandler())


# =====================================================================
# VALIDATOR
# =====================================================================
class RewardValidator:
    @staticmethod
    def validate_command(command: RewardCommand) -> None:
        if not isinstance(command.reward_type, RewardType):
            raise InvalidRewardException(f"Unknown reward type: {command.reward_type}")

        if command.value < 0:
            raise InvalidRewardException(
                f"Negative reward value not allowed: {command.value}"
            )

        if command.reward_type == RewardType.ITEM:
            if "item_name" not in command.metadata or not command.metadata["item_name"]:
                raise InvalidRewardException("Missing 'item_name' for item reward.")
            if "item_type" not in command.metadata or not command.metadata["item_type"]:
                raise InvalidRewardException("Missing 'item_type' for item reward.")
            try:
                ItemType(command.metadata["item_type"])
            except ValueError:
                raise InvalidRewardException(
                    f"Invalid item type: {command.metadata['item_type']}"
                )

        elif command.reward_type == RewardType.TITLE:
            if (
                "title_name" not in command.metadata
                or not command.metadata["title_name"]
            ):
                raise InvalidRewardException("Missing 'title_name' for title reward.")

        elif command.reward_type == RewardType.ARTIFACT:
            if (
                "artifact_name" not in command.metadata
                or not command.metadata["artifact_name"]
            ):
                raise InvalidRewardException(
                    "Missing 'artifact_name' for artifact reward."
                )

    @staticmethod
    def check_idempotency(db: Session, quest_id: uuid.UUID) -> None:
        stmt = select(HunterQuest).where(HunterQuest.quest_id == quest_id)
        hq = db.execute(stmt).scalars().first()
        if hq and hq.status in (QuestStatus.REWARDED, QuestStatus.ARCHIVED):
            raise DuplicateRewardException(
                f"Quest '{quest_id}' has already been rewarded."
            )


# =====================================================================
# REWARD ENGINE
# =====================================================================
class RewardEngine:
    def __init__(
        self,
        registry: RewardRegistry = reward_registry,
        validator: RewardValidator = RewardValidator(),
    ):
        self.registry = registry
        self.validator = validator

    def grant_rewards(
        self,
        db: Session,
        user_id: uuid.UUID,
        commands: List[RewardCommand],
        source: RewardSource,
        quest_id: Optional[uuid.UUID] = None,
        hunter_quest_id: Optional[uuid.UUID] = None,
        manage_transaction: bool = True,
    ) -> RewardResult:
        if quest_id and hunter_quest_id is None:
            self.validator.check_idempotency(db, quest_id)

        for cmd in commands:
            self.validator.validate_command(cmd)

        result = RewardResult(success=False, rewards=commands)

        ctx = RewardHandlerContext(
            db=db,
            user_id=user_id,
            source=source,
            result=result,
            quest_id=quest_id,
            hunter_quest_id=hunter_quest_id,
        )

        try:
            with db.begin_nested():
                for cmd in commands:
                    handler = self.registry.resolve(cmd.reward_type)
                    if not handler:
                        raise InvalidRewardException(
                            f"No handler registered for {cmd.reward_type}"
                        )
                    handler.handle(ctx, cmd)

                summary_parts = []
                if result.summary.xp_granted > 0:
                    summary_parts.append(f"{result.summary.xp_granted} XP")
                if result.summary.gold_granted > 0:
                    summary_parts.append(f"{result.summary.gold_granted} Gold")
                if result.summary.items_granted:
                    summary_parts.append(
                        f"Items: {', '.join(result.summary.items_granted)}"
                    )
                if result.summary.titles_granted:
                    summary_parts.append(
                        f"Titles: {', '.join(result.summary.titles_granted)}"
                    )
                if result.summary.artifacts_granted:
                    summary_parts.append(
                        f"Artifacts: {', '.join(result.summary.artifacts_granted)}"
                    )

                details = (
                    f"Acquired rewards: {', '.join(summary_parts)} from {source.value}."
                )

                timeline_entry = HunterTimeline(
                    user_id=user_id,
                    event_type=TimelineEventType.ACTIVITY_COMPLETED,
                    source=f"RewardEngine:{source.value}",
                    title=f"Received Rewards from {source.value.capitalize()}",
                    details=details[:255],
                )
                db.add(timeline_entry)
                db.flush()

                result.timeline_entries.append(
                    {
                        "title": timeline_entry.title,
                        "details": timeline_entry.details,
                    }
                )

            if manage_transaction:
                db.commit()
            result.success = True

        except Exception as e:
            if manage_transaction:
                db.rollback()
            logger.error(f"Reward execution failed. Rolled back: {str(e)}")
            raise e

        if result.success:
            reward_granted_event = RewardGrantedEvent(
                user_id=user_id,
                source=source.value,
                correlation_id=ctx.correlation_id,
                reward_batch_id=ctx.reward_batch_id,
                quest_id=quest_id,
                data={
                    "total_xp": result.summary.xp_granted,
                    "total_gold": result.summary.gold_granted,
                    "items": result.summary.items_granted,
                },
            )
            result.events.append(reward_granted_event)

            if manage_transaction:
                for evt in result.events:
                    event_bus.publish(db, evt)

        return result
