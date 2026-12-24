# REST API Integration Guide — LEVELUP AI (Release 2 / Sprint 6)

This guide describes how to integrate with the **LEVELUP AI** REST API, covering Release 1 foundations and **Sprint 6 Modules 6–9: Enterprise Inventory & Equipment 2.0, History, Observability & Readiness** (`80` OpenAPI paths, `82` operations).

---

## 1. Base URL & Authentication

- **Base URL**: `http://localhost:8000/api/v1`
- **Authentication**: HTTP Bearer JWT Access Token in HTTP header:
  `Authorization: Bearer <access_token>`

---

## 2. Standardized Response Envelope (Sprint 6)

All Sprint 6 endpoints return a consistent envelope:

```json
{
  "success": true,
  "data": { ... },
  "error": null,
  "request_id": "89f0fe6e-52e0-4300-9f58-46a0ea073878",
  "timestamp": "2026-12-22T04:15:00Z"
}
```

Failure responses use the same envelope with `success: false`, `data: null`, and a structured `error` object:

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "LOOT_ALREADY_CLAIMED",
    "message": "Loot has already been claimed for this idempotency key.",
    "details": null
  },
  "request_id": "89f0fe6e-52e0-4300-9f58-46a0ea073878",
  "timestamp": "2026-12-22T04:15:00Z"
}
```

*(Release 1 endpoints under `/api/v1/equipment/{equip,unequip,loadout,items,consumables/use}` preserve their original response contracts for backward compatibility.)*

---

## 3. Core Endpoints Overview

### 3.1 Authentication & Quests (Release 1)
- `POST /api/v1/auth/register` — Register a new hunter profile
- `POST /api/v1/auth/login` — Authenticate and receive JWT tokens
- `POST /api/v1/auth/logout` — Revoke refresh token and (when `Authorization: Bearer` header is supplied) revoke the access token `jti`
- `POST /api/v1/auth/forgot-password` — Enumeration-safe password reset request (never returns raw reset tokens; outbound email delivery not yet integrated)
- `POST /api/v1/quests/generate` — Generate daily/weekly/monthly quests
- `PATCH /api/v1/quests/{id}/progress` — Update quest progress
- `POST /api/v1/quests/{id}/reward` — Claim quest rewards
- `POST /api/v1/progression/process` — **ADMIN-only** XP/Gold grant endpoint (non-negative bounds enforced)

### 3.2 Item Catalog (`Items`)
- `GET /api/v1/items?page=1&page_size=20&category=&rarity=&slot=&rank_requirement=&search=`
- `GET /api/v1/items/category/{category}`
- `GET /api/v1/items/rarity/{rarity}`
- `GET /api/v1/items/{item_id}`

### 3.3 Player Inventory (`Inventory`)
- `GET /api/v1/inventory` — Paginated inventory with category, type, rarity, container, equipped, favorite, and search filters
- `GET /api/v1/inventory/{item_id}` — Single owned item details
- `POST /api/v1/inventory/items` — **ADMIN-only** direct item grant (ordinary players receive `403` and acquire items via server-authoritative quest/dungeon/loot flows)
- `DELETE /api/v1/inventory/items/{item_id}?quantity=` — Remove partial quantity or full stack
- `POST /api/v1/inventory/items/{item_id}/split` — Split stack preserving stackability metadata
- `POST /api/v1/inventory/items/merge` — Merge compatible stacks
- `POST /api/v1/inventory/items/{item_id}/repair` — Repair durability and atomically persist a `repair_history` entry (rejects full-durability with `409` and insufficient gold with `422`)
- `POST /api/v1/inventory/items/{item_id}/favorite` — Toggle favorite flag
- `POST /api/v1/inventory/items/{item_id}/lock` — Toggle lock flag
- `GET /api/v1/inventory/capacity` — Slot capacity summary
- `GET /api/v1/inventory/weight` — Total weight and encumbrance penalties
- `GET /api/v1/inventory/search?q=` — Keyword and attribute search
- `GET /api/v1/inventory/history/repairs?item_id=&page=1&page_size=20` — Paginated repair history for the authenticated hunter (`page_size` max `100`)
- `GET /api/v1/inventory/history/trades?item_id=&role=all&page=1&page_size=20` — Paginated trade history where the authenticated hunter is sender or receiver (`role`: `all`, `sent`, `received`; `page_size` max `100`)

### 3.4 Inventory Containers (`Containers`)
- `GET /api/v1/inventory/containers`
- `POST /api/v1/inventory/containers`
- `GET /api/v1/inventory/containers/{container_id}`
- `GET /api/v1/inventory/containers/{container_id}/items`
- `POST /api/v1/inventory/containers/{container_id}/move`

### 3.5 Equipment & Loadouts (`Equipment`)
- `GET /api/v1/equipment` — Active equipped gear (envelope)
- `GET /api/v1/equipment/loadouts` — List all named loadouts (envelope)
- `POST /api/v1/equipment/loadouts` — Create named loadout (envelope)
- `PUT /api/v1/equipment/loadouts/{loadout_id}` — Update loadout name/default flag (envelope)
- `POST /api/v1/equipment/swap` — Atomic swap with recalculated stats (envelope)
- `GET /api/v1/equipment/stats` — Power, bonuses, and durability multipliers (envelope)
- Backward-compatible Release 1 routes: `POST /equip`, `POST /unequip`, `GET /loadout`, `GET /items`, `POST /consumables/use`

### 3.6 Consumables (`Consumables`)
- `POST /api/v1/inventory/consumables/{item_id}/use` — Consume an owned potion/buff item

### 3.7 Loot (`Loot`)
- `POST /api/v1/loot/roll` — Trusted server-side loot table preview (no client-controlled odds/rewards)
- `POST /api/v1/loot/claim` — Atomic, DB-enforced idempotent claim backed by `loot_claims` (`UNIQUE(user_id, idempotency_key)`, returns `409` on duplicate)
- `GET /api/v1/loot/history` — Paginated loot acquisition history

### 3.8 Transactional Outbox Observability (`Observability`, ADMIN-only)
- `GET /api/v1/observability/outbox/summary` — Aggregate status counts (`total`, `pending`, `processing`, `published`, `failed`, `expired_leases`, `retriable_pending`, `outbox_enabled`). Requires `ADMIN` role (`401` unauthenticated, `403` non-admin).
- `GET /api/v1/observability/outbox/events?status=&event_type=&expired_only=false&page=1&page_size=20` — Paginated outbox diagnostics (`page_size` max `100`). Raw `payload` values and `user_id` PII are redacted; returns `payload_keys` only.

### 3.9 System Health & Readiness (`System`)
- `GET /health/live` — Lightweight liveness probe (always `200 OK` when process is running; does not probe DB/Redis)
- `GET /health/ready` — Readiness probe verifying database connectivity, shared-pool Redis connectivity, scheduler state (`disabled` when `ENABLE_SCHEDULER=false`; `503` if enabled and stopped), and outbox counts (when `OUTBOX_ENABLED=true`). Returns `200 OK` when ready, `503 Service Unavailable` otherwise.
- `GET /health`, `GET /health/db`, `GET /health/cache` — Detailed component health diagnostics

### 3.10 Social System & Guilds (Sprint 7 Module 4)

All social DTOs strictly omit emails, password hashes, tokens, and internal security fields. Block relationships are enforced server-side with generic error responses (`404`/`403`) to prevent information leakage.

**Player Discovery & Privacy (`/api/v1/players`)**
- `GET /api/v1/players?q=&page=1&page_size=20` — Paginated search over active, non-blocked, non-private hunters
- `GET /api/v1/players/me/privacy` — Retrieve authenticated player's `profile_visibility` (`PUBLIC`, `FRIENDS_ONLY`, `PRIVATE`) and `bio`
- `PATCH /api/v1/players/me/privacy` — Update `profile_visibility` and `bio` (max 280 chars)
- `GET /api/v1/players/{user_id}` — Authenticated profile view (respects visibility and blocks)
- `GET /api/v1/players/{user_id}/public` — Optional-auth public profile view (respects visibility and blocks)

**Friendships (`/api/v1/friends`)** — canonical `(user_low_id < user_high_id)` pair ordering
- `GET /api/v1/friends?page=1&page_size=20` — List active friends
- `POST /api/v1/friends/requests` — Send friend request (supports `idempotency_key`; blocks self/duplicates/blocked pairs)
- `GET /api/v1/friends/requests/incoming?page=1&page_size=20` — Incoming `PENDING` requests
- `GET /api/v1/friends/requests/outgoing?page=1&page_size=20` — Outgoing `PENDING` requests
- `POST /api/v1/friends/requests/{request_id}/accept` — Recipient-only atomic CAS accept
- `POST /api/v1/friends/requests/{request_id}/reject` — Recipient-only atomic CAS reject
- `POST /api/v1/friends/requests/{request_id}/cancel` — Sender-only atomic CAS cancel
- `DELETE /api/v1/friends/{friend_id}` — Remove friendship

**Blocking (`/api/v1/blocks`)**
- `GET /api/v1/blocks?page=1&page_size=20` — List blocked players
- `POST /api/v1/blocks` — Block player (removes existing friendship, cancels pending friend requests and direct guild invitations between both users atomically)
- `DELETE /api/v1/blocks/{blocked_id}` — Unblock player

**Guilds (`/api/v1/guilds`)** — roles: `LEADER`, `OFFICER`, `MEMBER` (DB partial unique index enforces at most 1 `LEADER` per guild)
- `POST /api/v1/guilds` — Create guild (`name`, `tag`, `description`, `visibility`, `max_members` 2–200)
- `GET /api/v1/guilds?q=&page=1&page_size=20` — Search active `PUBLIC` guilds
- `GET /api/v1/guilds/me` — List active guilds the authenticated player belongs to
- `GET /api/v1/guilds/{guild_id}` — Guild details (private guilds restricted to members)
- `PATCH /api/v1/guilds/{guild_id}` — Update description/capacity (`LEADER`/`OFFICER`) or visibility (`LEADER`)
- `POST /api/v1/guilds/{guild_id}/disband` — Soft-disband guild, cancel pending invitations, release members (`LEADER` only)
- `GET /api/v1/guilds/{guild_id}/members?page=1&page_size=20` — Paginated guild roster
- `POST /api/v1/guilds/{guild_id}/join` — Join `PUBLIC` guild (capacity enforced under `FOR UPDATE` guild lock; respects leader blocks)
- `POST /api/v1/guilds/{guild_id}/leave` — Leave guild (`LEADER` must transfer leadership or disband first)
- `DELETE /api/v1/guilds/{guild_id}/members/{member_user_id}` — Kick member (`LEADER` can kick `OFFICER`/`MEMBER`; `OFFICER` can kick `MEMBER`)
- `PATCH /api/v1/guilds/{guild_id}/members/{member_user_id}/role` — Assign `OFFICER`/`MEMBER` (`LEADER` only)
- `POST /api/v1/guilds/{guild_id}/transfer-leadership` — Atomic leadership handoff (`LEADER` only; demotes old leader to `OFFICER` first)
- `POST /api/v1/guilds/{guild_id}/invitations` — Send expirable invitation (`LEADER`/`OFFICER`; configurable via `GUILD_INVITATION_EXPIRATION_HOURS`, default `72`; respects blocks)
- `GET /api/v1/guilds/{guild_id}/invitations?status=&page=1&page_size=20` — List guild invitations (`LEADER`/`OFFICER`)
- `GET /api/v1/guilds/invitations?status=&page=1&page_size=20` — List received invitations
- `POST /api/v1/guilds/invitations/{invitation_id}/accept` — Invitee atomic CAS accept with expiry, block, and capacity checks
- `POST /api/v1/guilds/invitations/{invitation_id}/reject` — Invitee reject
- `POST /api/v1/guilds/invitations/{invitation_id}/cancel` — Inviter or `LEADER` cancel

**Social & Guild Outbox Events**
`friend_request_created`, `friend_request_accepted`, `friend_request_rejected`, `friend_request_cancelled`, `friendship_removed`, `player_blocked`, `player_unblocked`, `guild_created`, `guild_updated`, `guild_disbanded`, `guild_invitation_created`, `guild_invitation_accepted`, `guild_invitation_rejected`, `guild_invitation_cancelled`, `guild_invitation_expired`, `guild_membership_changed`, `guild_leadership_transferred`.

**Account Deletion Retention Policy**
Deleting a user who leads an active guild automatically promotes the longest-tenured `OFFICER` (else longest-tenured `MEMBER`) to `LEADER`, or soft-disbands the guild if empty. `guilds.leader_id` and `guild_invitations.inviter_id` use `ON DELETE SET NULL`.

### 3.11 Notifications & Activity Feed (Sprint 7 Module 5)

Persistent, idempotent notifications and privacy-aware activity milestones processed at-least-once through the existing `EventBus` and `OutboxRelayService` (`source_event_id` unique constraints with savepoint-safe duplicate handling prevent duplicate records across retries and worker restarts).

**Notifications (`/api/v1/notifications`)** — categories: `SYSTEM`, `SOCIAL`, `GUILD`, `PROGRESSION`, `DUNGEON`
- `GET /api/v1/notifications?category=&is_read=&include_archived=false&page=1&page_size=20` — Paginated inbox
- `GET /api/v1/notifications/unread-count` — Unread non-archived count
- `POST /api/v1/notifications/read-all` — Bulk mark unread non-archived notifications as read
- `POST /api/v1/notifications/{notification_id}/read` — Mark individual notification as read
- `POST /api/v1/notifications/{notification_id}/archive` — Soft-archive notification
- `DELETE /api/v1/notifications/{notification_id}` — Permanently delete owned notification

**Activity Feed (`/api/v1/activity`)** — categories: `SOCIAL`, `GUILD`, `PROGRESSION`
- `GET /api/v1/activity?category=&guild_id=&page=1&page_size=20` — Personalized feed respecting active accounts, blocks (both directions), event visibility, and current `Profile.profile_visibility`
- `GET /api/v1/activity/me?category=&page=1&page_size=20` — Authenticated player's activity timeline
- `GET /api/v1/activity/players/{user_id}?category=&page=1&page_size=20` — Player activity timeline (privacy & block filtered)
- `GET /api/v1/activity/guilds/{guild_id}?page=1&page_size=20` — Guild activity feed (private guilds restricted to members)

### 3.12 Advanced Quest & Mission Engine (Sprint 7 Module 6)

Extends the existing quest bounded context with multi-objective tracking, prerequisites, quest chains, repeatable quests with cooldowns, expiration (`EXPIRED`), atomic single-payout claims (`quest_claims` + `EconomyService` gold ledger), and idempotent event-driven objective progression (`quest_event_receipts`).

**Objective types:** `kill_enemy`, `defeat_boss`, `complete_dungeon`, `collect_item`, `reach_level`, `acquire_equipment`, `complete_quest`, `guild_activity`.

**Authoritative event sources:** `dungeon_raid_completed`, `dungeon_raid_rewarded`, `level_up`, `quest_rewarded`, `item_granted`, `guild_created`, `guild_invitation_accepted`, `guild_membership_changed`, `guild_leadership_transferred`.

**New/extended endpoints under `/api/v1/quests`** (existing Release 1 routes preserved):
- `GET /api/v1/quests/active?page=1&page_size=20` — Paginated `ACCEPTED`/`IN_PROGRESS` quests with per-objective progress
- `GET /api/v1/quests/progress` — Active and completed quest objective progress breakdown
- `POST /api/v1/quests/{id}/claim` — Atomic, idempotent reward claim from `COMPLETED` or `VERIFIED` state (writes `quest_claims`, `quest_history`, and `gold_ledger` in one transaction)
- `POST /api/v1/quests/{id}/accept` — Validates `min_level` and `prerequisite_quest_id`, sets `expires_at` from `duration_hours`, and initializes `hunter_quest_objectives`

---

### 3.13 Combat & Enemy Encounter Engine (Sprint 8 Module 1)

Server-authoritative turn-based combat reusing `CombatEngine`, `StatCalculationEngine`, `SkillEngine`, `RewardEngine`, and `EconomyService` (zero direct `Profile.gold` mutations; client payloads never supply damage, HP, rewards, or combat outcome).

**Endpoints under `/api/v1/combat`:**
- `GET /api/v1/combat/enemies?is_boss=&enemy_type=&page=1&page_size=20` — List active enemy definitions
- `POST /api/v1/combat/enemies` — **ADMIN-only** enemy definition creation
- `GET /api/v1/combat/enemies/{enemy_id}` — Enemy details
- `POST /api/v1/combat/encounters` — Start encounter (optional `dungeon_raid_id`, `duration_minutes`)
- `GET /api/v1/combat/encounters?status=&page=1&page_size=20` — Paginated encounter history
- `GET /api/v1/combat/encounters/{encounter_id}` — Encounter state and immutable turn-by-turn `action_logs`
- `POST /api/v1/combat/encounters/{encounter_id}/actions` — Execute `BASIC_ATTACK`, `MAGIC_ATTACK`, `SKILL`, `DEFEND`, or `FLEE` with optional `skill_id` & `idempotency_key`
- `POST /api/v1/combat/encounters/{encounter_id}/cancel` — Cancel active encounter

**Authoritative combat events:** `enemy_defeated` (advances `kill_enemy` quest objectives), `boss_defeated` (advances `defeat_boss` quest objectives), `combat_victory`, `combat_defeat`.

### 3.14 Equipment-Aware Combat & Stat Integration (Sprint 8 Module 2)

Extends `EquipmentEngine` and `CombatService` so equipped gear, valid enhancements, and durability directly affect authoritative combat calculations and persist an immutable `player_stats_snapshot` on each `CombatEncounter` at creation.

**Calculation order & rules:**
1. **Base & Progression Attributes:** `HunterAttributeModel.base_value + bonus_value` (fallback when no attribute records exist: `10 + max(0, profile.level - 1)` for `STR`/`AGI`/`VIT`/`INT`/`PER`, `10` for `LUCK`). `HunterAttributeModel.equipment_bonus` is excluded when aggregating live gear to prevent double-counting.
2. **Active Equipment Validation (`EquipmentEngine.calculate_effective_combat_bonuses()`):** Resolves the default `Loadout` (`Equipment` rows with `affixes` eagerly loaded), falling back to `InventoryItem.is_equipped == True` when no default loadout slots exist. Enforces ownership (`item.user_id == hunter_id`), soft-delete exclusion (`deleted_at IS NULL`), slot-type compatibility (`VALID_SLOT_TYPES`), and deduplication by both `item.id` and `affix.id`.
3. **Enhancement & Durability Scaling:** `enchant_level` is clamped to `[0, 15]` at `+5%` per level on `power_bonus` and `properties["stat_modifiers"]`. Durability multipliers mirror `DurabilityEngine`: `0.0` (broken, `current_durability <= 0`, skipped), `0.5` (`< 20%` of `max_durability`), `1.0` (healthy). Flat `ItemAffix` bonuses are scaled by durability only.
4. **Buffs & Derived Stats (`StatCalculationEngine.calculate_stats()`):** Applies `HunterAttributeModel.buff_bonus`, computes `attack_power`, `magic_power`, `defense`, `magic_defense`, `max_hp`, `max_mp`, capped/rounded rates (`critical_chance`, `critical_damage`, `accuracy`, `evasion`, `attack_speed`), and `power_score`.
5. **Immutable Encounter Snapshot:** `start_encounter()` persists `player_stats_snapshot` (`snapshot_version: 1`, derived stats, `attribute_totals`, `equipment_bonuses`, `buff_bonuses`, `equipped_item_ids`, `broken_item_ids`, `skipped_item_ids`, `loadout_id`) atomically with encounter creation. `submit_action()` reads from `player_stats_snapshot` on every turn (falling back to live computation only for legacy pre-`0013` rows where the snapshot is `NULL`). Equipping/unequipping gear mid-fight does not alter an active encounter; new encounters reflect updated gear.

### 3.15 Combat Status Effects, Buffs & Debuffs Engine (Sprint 8 Module 3)

Extends `CombatService` with the pure, deterministic `StatusEffectEngine` and persistent `combat_status_effects` table (`0014_combat_status_effects`). Clients never supply effect magnitude, duration, stacks, or probability — all effects originate exclusively from authoritative `Skill.scaling` (`status_effects` / `buff_effect`) or `ADMIN`-managed `EnemyDefinition.status_effects` / `status_resistances`.

**Supported effect types (`StatusEffectType`):**
- **Offensive (DOT):** `POISON`, `BURN`, `BLEED`
- **Defensive:** `DEFENSE_UP`, `DAMAGE_REDUCTION`, `SHIELD`
- **Control (CC):** `STUN`, `FREEZE`, `SILENCE`
- **Positive:** `ATTACK_UP`, `CRIT_CHANCE_UP`, `REGEN`
- **Negative:** `ATTACK_DOWN`, `DEFENSE_DOWN`, `ACCURACY_DOWN`, `EVASION_DOWN`

**Stacking policies (`StackPolicy`):** `UNIQUE`, `REFRESH`, `STACK` (bounded `max_stacks <= 5`), `REPLACE`, `HIGHEST_VALUE`.

**Hard server bounds:** `duration_turns` `[1, 20]`, `max_stacks` `[1, 5]`, percentage magnitude `[0.0, 0.80]`, flat magnitude `[0.0, 10000]`, damage reduction cap `0.75`.

**Turn lifecycle & tick order (`POST /api/v1/combat/encounters/{encounter_id}/actions`):**
1. Lock encounter (`FOR UPDATE`), verify ownership, replay `idempotency_key` if previously processed.
2. Validate `ACTIVE` state, expiration, and optimistic turn CAS (`turn_number + 1`).
3. Player start-of-turn DOT/HOT tick (`last_tick_turn != current_turn` prevents double-ticking); resolve `DEFEAT` if HP `<= 0`.
4. Enforce control restrictions (`SILENCE` rejects `SKILL` before spending MP/cooldown; `STUN`/`FREEZE` skips player action with `STATUS_SKIPPED`).
5. Compute effective stats deterministically without mutating `player_stats_snapshot`: `base -> flat -> percentage -> clamp`.
6. Resolve action, `DAMAGE_REDUCTION`, FIFO `SHIELD` absorption, and authoritative `Skill.scaling` status effect applications.
7. Decrement & expire player effects where `applied_turn < current_turn` (prevents same-turn premature decay and double-decrement).
8. Check enemy HP → `VICTORY` if `<= 0`.
9. Enemy start-of-turn DOT/HOT tick; check `VICTORY` if HP `<= 0`.
10. Enemy attack (skipped if `STUN`/`FREEZE`), defend/reduction/shield mitigation, and authoritative `EnemyDefinition.status_effects` roll on hit.
11. Decrement & expire enemy effects where `applied_turn < current_turn`.
12. Check player HP → `DEFEAT` if `<= 0`, then reconcile `combat_status_effects` atomically.

**Domain events (`EventType`):** `combat_status_applied`, `combat_status_expired`, `combat_status_removed`, `combat_status_resisted`, `combat_status_triggered` (collected via `uow.collect_event()` for transactional outbox safety).

**API DTO addition:** `CombatEncounterSchema.active_effects` exposes active `CombatStatusEffectSchema` rows; `EnemySchema` / `CreateEnemyRequest` (ADMIN only) support optional `status_effects` and `status_resistances`.

---

## 4. Database Migrations & Deployment Notes

- **Alembic Migrations:** Run `alembic upgrade head` from `backend/` (revisions `0001_initial_schema` → `0014_combat_status_effects`; `62` tables including `enemy_definitions`, `combat_encounters` with nullable JSON `player_stats_snapshot`, `combat_status_effects`, `combat_action_logs`, and `combat_reward_claims`). `0009`–`0014` guard downgrade against populated data.
- **Redis Pooling:** Shared thread-safe `ConnectionPool` configured via `REDIS_URL`, `REDIS_MAX_CONNECTIONS` (default `20`), `REDIS_SOCKET_CONNECT_TIMEOUT` (default `0.5s`), and `REDIS_SOCKET_TIMEOUT` (default `0.5s`), gracefully disconnected on shutdown.
- **Transactional Outbox (`ADR-015`):** Controlled by `OUTBOX_ENABLED` (default `false` for synchronous compatibility) and `OUTBOX_MAX_ATTEMPTS` (default `5`). When enabled, events persist atomically with business state and are relayed via `FOR UPDATE SKIP LOCKED` with lease recovery and worker fencing inside `python -m app.scheduler.worker`.
- **Scheduler:** Disabled by default (`ENABLE_SCHEDULER=false`) to prevent duplicate jobs across multi-worker API deployments. Enable on the dedicated scheduler worker process.
- **Security:** Production/staging startup fails fast if `JWT_SECRET_KEY` is missing, shorter than 32 characters, or matches a known default.

---

## 5. OpenAPI Interactive Documentation

When running in development mode (`DEBUG=True`), interactive documentation is available at:
- **Swagger UI**: `http://localhost:8000/docs`
- **ReDoc**: `http://localhost:8000/redoc`
- **OpenAPI JSON Spec**: `http://localhost:8000/openapi.json`
