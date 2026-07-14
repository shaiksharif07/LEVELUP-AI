# ADR-006: state-machine

## Status
Approved

## Context
As the complexity of quest lifecycles grows, managing quest state transitions manually or implicitly across multiple API endpoints, subscribers, or service functions increases the risk of state inconsistency. For example, a quest could be double-rewarded, bypass verification logic, or fail to transition to the correct state, leading to a fragmented event stream and bugs.

## Decision
Every state transition of a `HunterQuest` must pass exclusively through the `QuestLifecycleEngine`. 
- Mutation of `HunterQuest.status` directly via services or subscribers is strictly prohibited.
- The lifecycle engine exposes single-responsibility methods corresponding to valid FSM transitions:
  - `accept_quest`: `AVAILABLE` -> `ACCEPTED`
  - `start_quest`: `ACCEPTED` -> `IN_PROGRESS`
  - `update_progress`: Handles progress calculation and auto-completion transition (`IN_PROGRESS` -> `COMPLETED`)
  - `verify_quest`: `COMPLETED` -> `VERIFIED` (upon successful verification checks)
  - `reward_quest`: `VERIFIED` -> `REWARDED` (performs idempotency checks)
  - `archive_quest`: `REWARDED` / `FAILED` -> `ARCHIVED`
  - `fail_quest`: Active states -> `FAILED`
  - `expire_quest`: Active states -> `FAILED` (if deadline exceeded)

## Consequences
- **Single Source of Truth**: State machine rules, transition guards, and lifecycle validations are centralized and easily auditable.
- **Reliable Event Streaming**: Domain events are guaranteed to be published consistently during state changes since they are bound to the transition methods.
- **Encapsulated Business Logic**: The codebase prevents bypassing security or business rules (such as awarding XP for an unverified quest).
