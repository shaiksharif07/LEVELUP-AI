# ADR-010: idempotency

## Status
Approved

## Context
In distributed web systems or message-queue-based infrastructures (e.g. Celery workers, webhook handlers, retried client API requests due to network failure), duplicate deliveries and race conditions are common. If operations like distributing quest rewards, archiving quests, or generating daily quests are not idempotent, it leads to duplication bugs, double-reward exploits, redundant timeline chronicles, and database clutter.

## Decision
We mandate that all critical quest lifecycle, reward, and generation operations must be designed to be idempotent:
1. **Reward Operations**:
   - The `QuestLifecycleEngine.reward_quest` method must perform an early-exit check. If the quest status is already `REWARDED` or `ARCHIVED`, it must return the quest immediately without re-snapshotting or publishing downstream reward events.
2. **Archive Operations**:
   - The `QuestLifecycleEngine.archive_quest` method must exit early if the quest status is already `ARCHIVED`.
3. **Quest Generation**:
   - Quest generation workflows (automated daily/weekly tasks) must check if a quest has already been generated for the target period.
   - Use compound unique constraints on the database level (e.g. unique index on `(user_id, date, quest_template_id)`) or execute presence checks in services before inserting new records.

## Consequences
- **Robustness**: The system is resilient to network retries, duplicate task execution, and client double-submits.
- **Exploit Prevention**: Prevents players from exploiting latency to double-claim items, gold, or XP.
- **Database Consistency**: Eliminates redundant, duplicate rows for historical records and active quest logs.
