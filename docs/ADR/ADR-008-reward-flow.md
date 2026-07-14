# ADR-008: reward-flow

## Status
Approved

## Context
When a quest transitions to the `VERIFIED` state, the player is eligible to receive rewards (such as XP, gold, attributes, items, titles, achievements). Distributing these rewards involves multiple domain modules. Hardcoding these downstream updates directly into the quest engine creates tight coupling and violates the Single Responsibility Principle, making it difficult for future developers to understand, maintain, or extend the reward sequence.

## Decision
We establish a clean, decoupled, and sequential pipeline for reward execution. The lifecycle execution triggers downstream systems asynchronously or via synchronous event handlers in a specific logical order:

```
QuestLifecycleEngine (verifies & rewards state transition)
       │
       ▼ (emits QuestRewardedEvent)
Reward Engine (subscribes & orchestrates rewards snapshot mapping)
       │
       ├─► XP Engine (applies XP, processes level-ups, emits LEVEL_UP event)
       │
       ├─► Inventory (adds titles, custom drops, equipment items to player inventory)
       │
       ├─► Achievements (evaluates progress triggers, unlocks achievements)
       │
       └─► Timeline (logs player chronicle event audit record)
```

1. **QuestLifecycleEngine**: Marks the `HunterQuest` status to `REWARDED` and creates a snapshot of the rewards inside `QuestRewardedEvent` data.
2. **Reward Engine / Event Subscribers**: Subscribed handlers intercept this event and coordinate mapping the snapshot data to the corresponding sub-engines.
3. **XP Engine**: Receives the XP reward, updates player XP history, checks level boundaries, and triggers the `LEVEL_UP` and `STATS_UPDATED` events if a boundary is crossed.
4. **Inventory**: Awards gold and inserts items or titles into the hunter's inventory table.
5. **Achievements**: Checks condition updates (e.g. quest count or specific domain milestones achieved) and unlocks corresponding achievements.
6. **Timeline**: Creates a new history log entry reflecting the chronicle event of the completed quest.

## Consequences
- **Loose Coupling**: Domain logic remains completely segregated. The quest engine has no knowledge of how XP is stored, how levels are calculated, or how items are dropped.
- **Extensibility**: Future reward actions (e.g. adding a Quest Log notification or synchronizing to external profile sites) can be easily added as new event subscribers without touching core engines.
- **Traceability**: The reward flow sequence is straightforward to follow, audit, and debug.
