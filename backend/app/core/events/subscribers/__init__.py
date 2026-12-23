from app.core.events.subscribers.achievement_subscriber import (
    register_achievement_subscriber,
)
from app.core.events.subscribers.audit_subscriber import register_audit_subscriber
from app.core.events.subscribers.dungeon_subscriber import register_dungeon_subscriber
from app.core.events.subscribers.notification_subscriber import (
    register_notification_subscriber,
)
from app.core.events.subscribers.quest_subscriber import register_quest_subscriber
from app.core.events.subscribers.rank_subscriber import register_rank_subscriber
from app.core.events.subscribers.timeline_subscriber import register_timeline_subscriber
from app.core.events.subscribers.xp_subscriber import register_xp_subscriber
from app.services.dungeon_lifecycle_service import register_dungeon_lifecycle_subscriber


def register_all_subscribers() -> None:
    """
    Initializes and subscribes all system event handlers to the EventBus.
    """
    register_xp_subscriber()
    register_achievement_subscriber()
    register_notification_subscriber()
    register_quest_subscriber()
    register_timeline_subscriber()
    register_rank_subscriber()
    register_audit_subscriber()
    register_dungeon_subscriber()
    register_dungeon_lifecycle_subscriber()

