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
