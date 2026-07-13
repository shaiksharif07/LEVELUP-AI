# Database Schema: LEVELUP AI

This document specifies the normalized PostgreSQL relational database schema for LEVELUP AI, optimized for index efficiency, integrity, and future scale.

---

## 1. Schema Diagram (Entity Relationships)

```mermaid
erDiagram
    USERS ||--|| PROFILES : "has"
    USERS ||--o{ SESSIONS : "establishes"
    USERS ||--o{ REFRESH_TOKENS : "holds"
    USERS ||--o{ QUEST_PROGRESS : "tracks"
    USERS ||--o{ WORKOUT_LOGS : "logs"
    USERS ||--o{ XP_HISTORY : "accumulates"
    USERS ||--o{ INVENTORY : "possesses"
    USERS ||--o{ NOTIFICATIONS : "receives"
    USERS ||--o{ DAILY_STATISTICS : "aggregates"
    USERS ||--o{ AUDIT_LOGS : "records"

    PROFILES ||--o| TITLES : "equips"
    ACHIEVEMENTS }o--o| BADGES : "awards"
    QUESTS ||--o{ QUEST_PROGRESS : "instances"
    EXERCISE_LIBRARY ||--o{ WORKOUT_LOGS : "references"
```

---

## 2. Table Specifications

### A. Authentication & User Base
#### `users`
Core login credentials and state.
* `id` (UUID, Primary Key, Default: `gen_random_uuid()`)
* `username` (VARCHAR(50), Unique, Not Null)
* `email` (VARCHAR(255), Unique, Not Null)
* `hashed_password` (VARCHAR(255), Not Null)
* `is_active` (BOOLEAN, Default: `TRUE`, Not Null)
* `created_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

#### `profiles`
Extended game statistics and attributes linked 1-to-1 with a user.
* `user_id` (UUID, PK, FK -> `users.id` ON DELETE CASCADE)
* `level` (INTEGER, Default: `1`, Not Null)
* `xp` (INTEGER, Default: `0`, Not Null)
* `rank` (VARCHAR(5), Default: `'E'`, Not Null)
* `stat_points` (INTEGER, Default: `0`, Not Null)
* `strength` (INTEGER, Default: `10`, Not Null)
* `agility` (INTEGER, Default: `10`, Not Null)
* `vitality` (INTEGER, Default: `10`, Not Null)
* `intelligence` (INTEGER, Default: `10`, Not Null)
* `sense` (INTEGER, Default: `10`, Not Null)
* `equipped_title_id` (UUID, Nullable, FK -> `titles.id` ON SET NULL)
* `updated_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

---

### B. Gamification Configurations
#### `levels`
Reference table for XP steps.
* `level` (INTEGER, Primary Key)
* `xp_required` (INTEGER, Not Null)
* `reward_stat_points` (INTEGER, Default: `5`, Not Null)

#### `titles`
Unlockable equipable titles that grant bonuses.
* `id` (UUID, Primary Key)
* `name` (VARCHAR(100), Unique, Not Null)
* `description` (TEXT, Not Null)
* `stat_bonuses` (JSONB, Default: `'{}'::jsonb`, Not Null) -- e.g., `{"strength": 2, "vitality": 3}`
* `created_at` (TIMESTAMPTZ, Default: `NOW()`)

#### `badges`
Graphical elements illustrating milestones.
* `id` (UUID, Primary Key)
* `name` (VARCHAR(100), Unique, Not Null)
* `image_url` (VARCHAR(255), Not Null)
* `description` (TEXT, Not Null)

#### `achievements`
System milestones awarding XP and Badges.
* `id` (UUID, Primary Key)
* `name` (VARCHAR(100), Unique, Not Null)
* `description` (TEXT, Not Null)
* `criteria` (JSONB, Not Null) -- e.g., `{"exercise_type": "pushup", "total_reps": 1000}`
* `xp_reward` (INTEGER, Not Null)
* `badge_id` (UUID, Nullable, FK -> `badges.id` ON SET NULL)

---

### C. Quests & Activities
#### `quests`
Quest metadata templates.
* `id` (UUID, Primary Key)
* `title` (VARCHAR(100), Not Null)
* `description` (TEXT, Not Null)
* `quest_type` (VARCHAR(20), Not Null) -- `DAILY`, `PENALTY`, `DUNGEON`
* `requirements` (JSONB, Not Null) -- e.g., `{"exercises": [{"name": "Pushups", "count": 100}]}`
* `xp_reward` (INTEGER, Not Null)

#### `quest_progress`
Tracks active instances of user quests.
* `id` (UUID, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `quest_id` (UUID, Not Null, FK -> `quests.id` ON DELETE CASCADE)
* `current_state` (JSONB, Not Null) -- e.g., `{"exercises": [{"name": "Pushups", "current": 45, "target": 100}]}`
* `status` (VARCHAR(20), Default: `'IN_PROGRESS'`, Not Null) -- `IN_PROGRESS`, `COMPLETED`, `FAILED`
* `started_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)
* `completed_at` (TIMESTAMPTZ, Nullable)

---

### D. Workouts & Tracking
#### `exercise_library`
Normalized exercise options.
* `id` (UUID, Primary Key)
* `name` (VARCHAR(100), Unique, Not Null)
* `category` (VARCHAR(50), Not Null) -- `STRENGTH`, `CARDIO`, `MINDFULNESS`, `INTELLECT`
* `description` (TEXT)

#### `workout_logs`
Chronicles individual workout performances.
* `id` (UUID, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `exercise_id` (UUID, Not Null, FK -> `exercise_library.id`)
* `reps` (INTEGER, Nullable)
* `weight_kg` (NUMERIC(6,2), Nullable)
* `duration_seconds` (INTEGER, Nullable)
* `distance_meters` (INTEGER, Nullable)
* `logged_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

---

### E. Progression Logs & Inventory
#### `xp_history`
Granular ledger tracking all XP gains/losses.
* `id` (BIGSERIAL, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `amount` (INTEGER, Not Null)
* `source_type` (VARCHAR(50), Not Null) -- `QUEST`, `DUNGEON`, `ACHIEVEMENT`
* `reference_id` (UUID, Nullable)
* `logged_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

#### `inventory`
Acquired items (e.g. potions, equipment slots, cosmetics).
* `id` (UUID, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `item_type` (VARCHAR(50), Not Null)
* `properties` (JSONB, Default: `'{}'::jsonb`, Not Null)
* `acquired_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

---

### F. Sessions, Metrics, & Audits
#### `sessions`
Short-term browser contexts.
* `id` (UUID, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `ip_address` (INET, Nullable)
* `user_agent` (VARCHAR(512), Nullable)
* `created_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

#### `refresh_tokens`
Long-term auth tokens for JWT renewal.
* `id` (UUID, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `token_hash` (VARCHAR(255), Unique, Not Null)
* `expires_at` (TIMESTAMPTZ, Not Null)
* `is_revoked` (BOOLEAN, Default: `FALSE`, Not Null)
* `created_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

#### `notifications`
Realtime and persistent system banners.
* `id` (UUID, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `type` (VARCHAR(30), Not Null) -- `LEVEL_UP`, `DUNGEON_UNLOCK`, `SYSTEM`
* `message` (TEXT, Not Null)
* `is_read` (BOOLEAN, Default: `FALSE`, Not Null)
* `created_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

#### `daily_statistics`
Daily tracking cache for stats graphs.
* `id` (UUID, Primary Key)
* `user_id` (UUID, Not Null, FK -> `users.id` ON DELETE CASCADE)
* `date` (DATE, Not Null)
* `active_minutes` (INTEGER, Default: `0`, Not Null)
* `completed_quests` (INTEGER, Default: `0`, Not Null)
* `calories_burned` (INTEGER, Default: `0`, Not Null)

#### `audit_logs`
Compliance trails mapping system changes.
* `id` (BIGSERIAL, Primary Key)
* `user_id` (UUID, Nullable, FK -> `users.id` ON SET NULL)
* `action` (VARCHAR(100), Not Null) -- e.g., `PASSWORD_CHANGE`, `ADMIN_BAN`
* `target_table` (VARCHAR(50), Not Null)
* `change_diff` (JSONB, Nullable)
* `performed_at` (TIMESTAMPTZ, Default: `NOW()`, Not Null)

---

## 3. Indexing Strategy

To guarantee rapid queries under active loads:
- **Foreign Keys**: Index all FK targets (e.g. `idx_profiles_title` on `profiles(equipped_title_id)`) to avoid full table scans during joins.
- **Quest Completion lookup**: `CREATE INDEX idx_quest_progress_user_active ON quest_progress(user_id, status) WHERE status = 'IN_PROGRESS';`
- **Session invalidation check**: `CREATE UNIQUE INDEX idx_refresh_token_hash ON refresh_tokens(token_hash);`
- **JSONB Inverted Indexing**: Use GIN (Generalized Inverted Index) to speed up searches inside attributes:
  - `CREATE INDEX idx_achievements_criteria_gin ON achievements USING GIN (criteria);`
  - `CREATE INDEX idx_quest_progress_state_gin ON quest_progress USING GIN (current_state);`
- **Historical Partitioning Index**: Ensure time-series tables contain compound indices bound to dates.

---

## 4. Future Scalability

1. **Table Partitioning (Time-Series)**:
   - Tables like `workout_logs`, `xp_history`, and `audit_logs` will grow lineally. In production, we will partition these tables by month/year (e.g., `workout_logs_y2026m07`) using native PostgreSQL partitioning.
2. **Read/Write Splitting**:
   - Route primary inserts (authentications, workout logs additions) to the primary database, while directing analytical summary queries (daily progress charts) to read replicas.
3. **Database Sharding**:
   - If user growth reaches millions, we can shard PostgreSQL databases by hashing the `user_id` UUID, ensuring user-specific rows reside on local physical shards.
4. **Archival Policy**:
   - Periodically compress and move historical rows in `audit_logs` and `xp_history` older than 1 year to low-cost archival storage (e.g. S3 cold storage).
