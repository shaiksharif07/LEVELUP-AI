# ADR 013: Equipment Loadouts, Slot Compatibility, and Loot Drops

## Status
Accepted

## Context
In **LEVELUP AI**, Hunters acquire Weapons, Armor, Artifacts, and Consumables through dungeons, quests, and rewards. A robust equipment system requires strict slot assignment, rank/level gating, cumulative stat bonus aggregation, and drop tables.

## Decision
1. **Equipment Slot Loadout**:
   - 10 dedicated equipment slots: `WEAPON_MAIN`, `WEAPON_OFF`, `HELMET`, `CHEST`, `LEGS`, `BOOTS`, `RING`, `NECKLACE`, `ARTIFACT_SLOT_1`, `ARTIFACT_SLOT_2`.
   - Equipping an item into an occupied slot automatically swaps the previously equipped item back to the inventory (`is_equipped=False`).
2. **Pure Domain Engines**:
   - `EquipmentEngine` validates slot type compatibility and aggregates total gear stats (`strength`, `agility`, `intelligence`, `hp`, `power`).
   - `LootEngine` processes probability rolls and streak multiplier curves.
3. **Access Policy**:
   - `EquipmentPolicy` extends `BasePolicy[Profile, InventoryItem]` evaluating hunter rank and level requirements prior to loadout mutations.

## Consequences
- Dynamic equipment power scores feed directly into the Hunter Power Engine and rank calculations.
- Clean separation between pure domain rules and persistence via `UnitOfWork`.
