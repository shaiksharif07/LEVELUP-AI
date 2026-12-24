from enum import Enum


class EventType(str, Enum):
    # User triggers
    WORKOUT_COMPLETED = "workout_completed"
    STUDY_COMPLETED = "study_completed"
    FINANCE_COMPLETED = "finance_completed"
    HABIT_COMPLETED = "habit_completed"

    # Domain transitions
    XP_EARNED = "xp_earned"
    STATS_UPDATED = "stats_updated"
    ACHIEVEMENT_UNLOCKED = "achievement_unlocked"
    LEVEL_UP = "level_up"
    RANK_UP = "rank_up"
    QUEST_GENERATED = "quest_generated"
    QUEST_ASSIGNED = "quest_assigned"
    QUEST_ACCEPTED = "quest_accepted"
    QUEST_STARTED = "quest_started"
    QUEST_COMPLETED = "quest_completed"
    QUEST_VERIFIED = "quest_verified"
    QUEST_REWARDED = "quest_rewarded"
    QUEST_FAILED = "quest_failed"
    QUEST_EXPIRED = "quest_expired"
    QUEST_ARCHIVED = "quest_archived"

    # Reward integration events
    REWARD_GRANTED = "reward_granted"
    XP_GRANTED = "xp_granted"
    GOLD_GRANTED = "gold_granted"
    ITEM_GRANTED = "item_granted"
    TITLE_GRANTED = "title_granted"
    ARTIFACT_GRANTED = "artifact_granted"
    DAILY_RESET_COMPLETED = "daily_reset_completed"

    # Dungeon / Gate events
    DUNGEON_RAID_STARTED = "dungeon_raid_started"
    DUNGEON_RAID_COMPLETED = "dungeon_raid_completed"
    DUNGEON_RAID_FAILED = "dungeon_raid_failed"
    DUNGEON_RAID_REWARDED = "dungeon_raid_rewarded"
    REWARDS_GRANTED = "rewards_granted"

    # Player-to-player trading events
    TRADE_CREATED = "trade_created"
    TRADE_ACCEPTED = "trade_accepted"
    TRADE_REJECTED = "trade_rejected"
    TRADE_CANCELLED = "trade_cancelled"
    TRADE_EXPIRED = "trade_expired"

    # Economy / gold ledger events (Sprint 7 Module 3)
    GOLD_CREDITED = "gold_credited"
    GOLD_DEBITED = "gold_debited"
    GOLD_TRANSFERRED = "gold_transferred"

    # Account lifecycle events (Sprint 7 Module 3.3)
    ACCOUNT_DELETED = "account_deleted"

    # Social & Guild events (Sprint 7 Module 4)
    FRIEND_REQUEST_CREATED = "friend_request_created"
    FRIEND_REQUEST_ACCEPTED = "friend_request_accepted"
    FRIEND_REQUEST_REJECTED = "friend_request_rejected"
    FRIEND_REQUEST_CANCELLED = "friend_request_cancelled"
    FRIENDSHIP_REMOVED = "friendship_removed"
    PLAYER_BLOCKED = "player_blocked"
    PLAYER_UNBLOCKED = "player_unblocked"
    GUILD_CREATED = "guild_created"
    GUILD_UPDATED = "guild_updated"
    GUILD_DISBANDED = "guild_disbanded"
    GUILD_INVITATION_CREATED = "guild_invitation_created"
    GUILD_INVITATION_ACCEPTED = "guild_invitation_accepted"
    GUILD_INVITATION_REJECTED = "guild_invitation_rejected"
    GUILD_INVITATION_CANCELLED = "guild_invitation_cancelled"
    GUILD_INVITATION_EXPIRED = "guild_invitation_expired"
    GUILD_MEMBERSHIP_CHANGED = "guild_membership_changed"
    GUILD_LEADERSHIP_TRANSFERRED = "guild_leadership_transferred"

    # Combat & Enemy Encounter events (Sprint 8 Module 1)
    ENEMY_DEFEATED = "enemy_defeated"
    BOSS_DEFEATED = "boss_defeated"
    COMBAT_VICTORY = "combat_victory"
    COMBAT_DEFEAT = "combat_defeat"

    # Combat Status Effect events (Sprint 8 Module 3)
    COMBAT_STATUS_APPLIED = "combat_status_applied"
    COMBAT_STATUS_EXPIRED = "combat_status_expired"
    COMBAT_STATUS_REMOVED = "combat_status_removed"
    COMBAT_STATUS_RESISTED = "combat_status_resisted"
    COMBAT_STATUS_TRIGGERED = "combat_status_triggered"
