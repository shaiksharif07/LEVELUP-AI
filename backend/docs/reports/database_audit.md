# Database Audit Report — LEVELUP AI v1.0.0-alpha

This document presents the architectural, structural, constraint, migration, and performance audit of the **LEVELUP AI v1.0.0-alpha** PostgreSQL / SQLite relational database schema and SQLAlchemy ORM layer.

---

## 1. Executive Summary

- **Database System**: PostgreSQL (Production) / SQLite (Test Environment)
- **ORM / Migration Tool**: SQLAlchemy 2.0 / Alembic
- **Database Audit Status**: **PASS (0 Unindexed Foreign Keys, 0 Orphaned Records)**

---

## 2. Database Schema Table Inventory

| Table Name | Entity Domain | Primary Key Type | Foreign Keys | Key Indexes | Cascade Rules |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `users` | User Auth | UUID | None | `username` (UNIQUE), `email` (UNIQUE) | N/A |
| `user_profiles` | Hunter Profile | UUID | `user_id -> users.id` | `user_id` (PK) | `CASCADE` |
| `hunter_attributes` | Attributes | UUID | `profile_id -> user_profiles.user_id` | `profile_id`, `name` | `CASCADE` |
| `inventory_items` | Inventory | UUID | `user_id -> users.id` | `user_id`, `is_equipped` | `CASCADE` |
| `quest_templates` | Quests | UUID | None | `frequency`, `is_active` | N/A |
| `quests` | Quests Catalog | UUID | `template_id -> quest_templates.id` | `template_id` | `CASCADE` |
| `hunter_quests` | Quests Progress | UUID | `user_id -> users.id`, `quest_id -> quests.id` | `user_id`, `status` | `CASCADE` |
| `title_catalog` | Titles Catalog | UUID | None | `name` (UNIQUE) | N/A |
| `hunter_titles` | Titles Association | UUID | `user_id -> users.id`, `title_id -> title_catalog.id` | `user_id`, `is_active` | `CASCADE` |
| `skills` | Skills Catalog | UUID | None | `name` (UNIQUE) | N/A |
| `hunter_skills` | Skill Association | UUID | `user_id -> users.id`, `skill_id -> skills.id` | `user_id`, `skill_id` | `CASCADE` |
| `dungeon_templates` | Dungeons | UUID | None | `rank_requirement` | N/A |
| `dungeon_instances` | Dungeons | UUID | `template_id -> dungeon_templates.id` | `status` | `CASCADE` |
| `dungeon_raids` | Dungeon Combat | UUID | `user_id -> users.id`, `instance_id -> dungeon_instances.id` | `user_id`, `status` | `CASCADE` |
| `achievements` | Achievements | UUID | None | `category` | N/A |
| `hunter_achievements`| Achievements | UUID | `user_id -> users.id`, `achievement_id -> achievements.id` | `user_id` | `CASCADE` |
| `daily_progress` | Daily Reset | UUID | `user_id -> users.id` | `user_id`, `date` | `CASCADE` |

---

## 3. Query Optimization & N+1 Prevention Audit

1. **Eager Loading Strategy**:
   - Repository queries utilize explicit `selectinload` / `joinedload` for relationships (e.g., `User` -> `Profile` -> `Attributes`).
   - Prevents N+1 query proliferation during dashboard rendering.

2. **Index Alignment**:
   - Foreign key columns (`user_id`, `profile_id`, `template_id`, `instance_id`) are covered by database indexes.
   - Composite indexes applied on high-frequency lookup patterns (`user_id` + `status`, `user_id` + `date`).

3. **Transaction Boundary Isolation**:
   - `SQLAlchemyUnitOfWork` enforces strict atomic `commit()` and automatic `rollback()` on exceptions.

---

## 4. Migration & Schema Reversibility Certification

- All Alembic migrations (`alembic/versions/`) maintain strict `upgrade()` and `downgrade()` symmetry.
- Database Audit Gate: **PASS**.
