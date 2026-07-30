import datetime
import uuid
from typing import Any, Dict, List

from app.core.events.event_types import EventType


class DomainEvent:
    """
    Base domain event carrying typed core fields.
    Enforces UUID conversion for the hunter ID.
    """

    def __init__(
        self,
        event_type: EventType,
        user_id: uuid.UUID | str,
        source: str,
        data: Dict[str, Any] | None = None,
    ):
        self.event_type = event_type
        if isinstance(user_id, str):
            self.user_id = uuid.UUID(user_id)
        else:
            self.user_id = user_id
        self.source = source
        self.data = data or {}


class QuestGeneratedEvent(DomainEvent):
    """
    Typed event containing metadata for newly generated quests.
    """

    def __init__(
        self,
        user_id: uuid.UUID | str,
        quest_id: uuid.UUID,
        template_id: uuid.UUID | None,
        frequency: str,
        metadata: Dict[str, Any],
    ):
        super().__init__(
            event_type=EventType.QUEST_GENERATED,
            user_id=user_id,
            source="QuestGenerationEngine",
            data={
                "quest_id": str(quest_id),
                "template_id": str(template_id) if template_id else None,
                "frequency": frequency,
                **metadata,
            },
        )


class QuestLifecycleEvent(DomainEvent):
    """Base event for all quest lifecycle transitions."""

    def __init__(
        self,
        event_type: EventType,
        user_id: uuid.UUID | str,
        quest_id: uuid.UUID,
        data: Dict[str, Any] | None = None,
    ):
        payload = {"quest_id": str(quest_id)}
        if data:
            payload.update(data)
        super().__init__(
            event_type=event_type,
            user_id=user_id,
            source="QuestLifecycleEngine",
            data=payload,
        )


class QuestAcceptedEvent(QuestLifecycleEvent):
    def __init__(self, user_id: uuid.UUID | str, quest_id: uuid.UUID):
        super().__init__(EventType.QUEST_ACCEPTED, user_id, quest_id)


class QuestStartedEvent(QuestLifecycleEvent):
    def __init__(self, user_id: uuid.UUID | str, quest_id: uuid.UUID):
        super().__init__(EventType.QUEST_STARTED, user_id, quest_id)


class QuestCompletedEvent(QuestLifecycleEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        quest_id: uuid.UUID,
        data: Dict[str, Any] | None = None,
    ):
        super().__init__(EventType.QUEST_COMPLETED, user_id, quest_id, data)


class QuestVerifiedEvent(QuestLifecycleEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        quest_id: uuid.UUID,
        data: Dict[str, Any] | None = None,
    ):
        super().__init__(EventType.QUEST_VERIFIED, user_id, quest_id, data)


class QuestRewardedEvent(QuestLifecycleEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        quest_id: uuid.UUID,
        data: Dict[str, Any] | None = None,
    ):
        super().__init__(EventType.QUEST_REWARDED, user_id, quest_id, data)


class QuestFailedEvent(QuestLifecycleEvent):
    def __init__(self, user_id: uuid.UUID | str, quest_id: uuid.UUID, reason: str):
        super().__init__(EventType.QUEST_FAILED, user_id, quest_id, {"reason": reason})


class QuestExpiredEvent(QuestLifecycleEvent):
    def __init__(self, user_id: uuid.UUID | str, quest_id: uuid.UUID):
        super().__init__(EventType.QUEST_EXPIRED, user_id, quest_id)


class QuestArchivedEvent(QuestLifecycleEvent):
    def __init__(self, user_id: uuid.UUID | str, quest_id: uuid.UUID):
        super().__init__(EventType.QUEST_ARCHIVED, user_id, quest_id)


class RewardEvent(DomainEvent):
    """Base event for all reward integration occurrences."""

    def __init__(
        self,
        event_type: EventType,
        user_id: uuid.UUID | str,
        source: str,
        correlation_id: uuid.UUID,
        reward_batch_id: uuid.UUID,
        quest_id: uuid.UUID | None = None,
        data: Dict[str, Any] | None = None,
    ):
        payload = {
            "correlation_id": str(correlation_id),
            "reward_batch_id": str(reward_batch_id),
            "quest_id": str(quest_id) if quest_id else None,
        }
        if data:
            payload.update(data)
        super().__init__(
            event_type=event_type,
            user_id=user_id,
            source=source,
            data=payload,
        )


class RewardGrantedEvent(RewardEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        source: str,
        correlation_id: uuid.UUID,
        reward_batch_id: uuid.UUID,
        quest_id: uuid.UUID | None = None,
        data: Dict[str, Any] | None = None,
    ):
        super().__init__(
            event_type=EventType.REWARD_GRANTED,
            user_id=user_id,
            source=source,
            correlation_id=correlation_id,
            reward_batch_id=reward_batch_id,
            quest_id=quest_id,
            data=data,
        )


class XPGrantedEvent(RewardEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        source: str,
        correlation_id: uuid.UUID,
        reward_batch_id: uuid.UUID,
        amount: int,
        quest_id: uuid.UUID | None = None,
    ):
        super().__init__(
            event_type=EventType.XP_GRANTED,
            user_id=user_id,
            source=source,
            correlation_id=correlation_id,
            reward_batch_id=reward_batch_id,
            quest_id=quest_id,
            data={"amount": amount},
        )


class GoldGrantedEvent(RewardEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        source: str,
        correlation_id: uuid.UUID,
        reward_batch_id: uuid.UUID,
        amount: int,
        quest_id: uuid.UUID | None = None,
    ):
        super().__init__(
            event_type=EventType.GOLD_GRANTED,
            user_id=user_id,
            source=source,
            correlation_id=correlation_id,
            reward_batch_id=reward_batch_id,
            quest_id=quest_id,
            data={"amount": amount},
        )


class ItemGrantedEvent(RewardEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        source: str,
        correlation_id: uuid.UUID,
        reward_batch_id: uuid.UUID,
        item_name: str,
        item_type: str,
        quantity: int,
        quest_id: uuid.UUID | None = None,
    ):
        super().__init__(
            event_type=EventType.ITEM_GRANTED,
            user_id=user_id,
            source=source,
            correlation_id=correlation_id,
            reward_batch_id=reward_batch_id,
            quest_id=quest_id,
            data={"item_name": item_name, "item_type": item_type, "quantity": quantity},
        )


class TitleGrantedEvent(RewardEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        source: str,
        correlation_id: uuid.UUID,
        reward_batch_id: uuid.UUID,
        title_name: str,
        quest_id: uuid.UUID | None = None,
    ):
        super().__init__(
            event_type=EventType.TITLE_GRANTED,
            user_id=user_id,
            source=source,
            correlation_id=correlation_id,
            reward_batch_id=reward_batch_id,
            quest_id=quest_id,
            data={"title_name": title_name},
        )


class ArtifactGrantedEvent(RewardEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        source: str,
        correlation_id: uuid.UUID,
        reward_batch_id: uuid.UUID,
        artifact_name: str,
        quest_id: uuid.UUID | None = None,
    ):
        super().__init__(
            event_type=EventType.ARTIFACT_GRANTED,
            user_id=user_id,
            source=source,
            correlation_id=correlation_id,
            reward_batch_id=reward_batch_id,
            quest_id=quest_id,
            data={"artifact_name": artifact_name},
        )


SYSTEM_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000000")


class DailyResetCompletedEvent(DomainEvent):
    """
    Typed event containing metadata for completed daily resets.
    """

    def __init__(
        self,
        reset_date: str | datetime.date,
        users_processed: int,
        quests_generated: int,
        quests_expired: int,
        duration_ms: float,
    ):
        super().__init__(
            event_type=EventType.DAILY_RESET_COMPLETED,
            user_id=SYSTEM_USER_ID,
            source="DailyResetService",
            data={
                "reset_date": str(reset_date),
                "users_processed": users_processed,
                "quests_generated": quests_generated,
                "quests_expired": quests_expired,
                "duration_ms": duration_ms,
            },
        )


class DungeonRaidEvent(DomainEvent):
    """Base event for all dungeon raid lifecycle transitions."""

    def __init__(
        self,
        event_type: EventType,
        user_id: uuid.UUID | str,
        raid_id: uuid.UUID,
        data: Dict[str, Any] | None = None,
    ):
        payload = {"raid_id": str(raid_id)}
        if data:
            payload.update(data)
        super().__init__(
            event_type=event_type,
            user_id=user_id,
            source="DungeonEngine",
            data=payload,
        )


class DungeonRaidStartedEvent(DungeonRaidEvent):
    def __init__(self, user_id: uuid.UUID | str, raid_id: uuid.UUID, instance_id: uuid.UUID):
        super().__init__(
            EventType.DUNGEON_RAID_STARTED,
            user_id,
            raid_id,
            {"instance_id": str(instance_id)},
        )


class DungeonRaidCompletedEvent(DungeonRaidEvent):
    def __init__(self, user_id: uuid.UUID | str, raid_id: uuid.UUID, elapsed_seconds: float):
        super().__init__(
            EventType.DUNGEON_RAID_COMPLETED,
            user_id,
            raid_id,
            {"elapsed_seconds": elapsed_seconds},
        )


class DungeonRaidFailedEvent(DungeonRaidEvent):
    def __init__(self, user_id: uuid.UUID | str, raid_id: uuid.UUID, reason: str):
        super().__init__(
            EventType.DUNGEON_RAID_FAILED,
            user_id,
            raid_id,
            {"reason": reason},
        )


class DungeonRaidRewardedEvent(DungeonRaidEvent):
    def __init__(
        self,
        user_id: uuid.UUID | str,
        raid_id: uuid.UUID,
        xp_earned: int,
        gold_earned: int,
        reward_context: Dict[str, Any],
    ):
        super().__init__(
            EventType.DUNGEON_RAID_REWARDED,
            user_id,
            raid_id,
            {
                "xp_earned": xp_earned,
                "gold_earned": gold_earned,
                "reward_context": reward_context,
            },
        )


class RewardsGrantedEvent(DomainEvent):
    """Event emitted when the RewardEngine successfully processes and grants rewards for an entity."""

    def __init__(
        self,
        user_id: uuid.UUID | str,
        target_entity_type: str,
        target_entity_id: uuid.UUID | str,
        xp_granted: int,
        gold_granted: int,
        items_granted: List[Dict[str, Any]],
        reward_context: Dict[str, Any],
    ):
        super().__init__(
            event_type=EventType.REWARDS_GRANTED,
            user_id=user_id,
            source="RewardEngine",
            data={
                "target_entity_type": target_entity_type,
                "target_entity_id": str(target_entity_id),
                "xp_granted": xp_granted,
                "gold_granted": gold_granted,
                "items_granted": items_granted,
                "reward_context": reward_context,
            },
        )

