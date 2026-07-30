# ADR-014: Hunter Progression System Architecture

## Status
Accepted

## Context
Phase C requires the complete implementation of the Hunter Progression System for LEVELUP AI, inspired by Solo Leveling. The hunter needs a cohesive progression framework encompassing attributes, combat mechanics, experience curves and leveling, skill progression, titles with passive stat modifiers, achievement tracking, and overall power score calculation.

## Decision
1. **Shared Kernel & Engine Result**: All progression engines (`LevelEngine`, `StatCalculationEngine`, `CombatEngine`, `SkillEngine`, `TitleEngine`, `AchievementEngine`, `ProgressionEngine`) return `EngineResult[T]` encapsulating status, primary payload, and domain events.
2. **Domain-Driven Design (DDD)**:
   - **Attributes**: Supports 6 attributes (`Strength`, `Agility`, `Vitality`, `Intelligence`, `Perception`, `Luck`) computed from base values, allocated bonus points, equipment bonuses, and title bonuses.
   - **Combat Engine**: Pure deterministic calculations for physical/magical damage, critical hits with multiplier caps, defense reduction, hit chance, and evasion chance.
   - **Level Engine**: Dynamic XP formula scaling with exponent 1.5, capped at level 100, granting 5 stat points and 1 skill point per level up.
   - **Skill Engine**: Hierarchical skill upgrades up to max level with cooldown reductions and damage scaling.
   - **Title & Achievement System**: Equipable titles offering passive stat bonuses and milestone achievement tracking with event dispatching.
   - **Progression Service & Event Pipeline**: Unified orchestrator delegating domain operations and publishing `HunterLevelUpEvent`, `AchievementCompletedEvent`, and `TitleGrantedEvent` through `EventBus`.
3. **Repository Pattern & Unit of Work**: Database persistence is isolated behind clean repository contracts (`SQLAlchemyHunterAttributeRepository`, `SQLAlchemySkillRepository`, `SQLAlchemyTitleRepository`, `SQLAlchemyAchievementRepository`).

## Consequences
- Clean separation between core pure calculations and database persistence.
- Complete backward compatibility with legacy endpoints and subscriber pipelines.
- 100% test coverage across unit, integration, edge-case, and concurrency test suites.
