# ADR-005: inventory-model

## Status
Approved

## Context
A hunter's inventory can contain weapons, armor, active titles, artifacts, consumables, and quest items. Creating separate tables for each category increases query complexity and schema clutter.

## Decision
We unified inventory management into a single `inventory_items` table.
1. An `ItemType` Enum (`weapon`, `armor`, `title`, `artifact`, `consumable`, `key`, `quest_item`) distinguishes classes.
2. A generic `power_bonus` integer supports passive power score increments from weapons/armor/titles.
3. An `is_equipped` boolean determines active equipment.

## Consequences
- Single table simplifies querying and database indexing.
- Seamless extension for future custom drops, daily rewards, and quest loot lists.
