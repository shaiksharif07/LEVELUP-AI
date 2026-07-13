# ADR-004: power-engine

## Status
Approved

## Context
Recruiters need a gamified, visible metric that measures the user's progress. Hardcoding simple counters lacks depth.

## Decision
We implemented a weighted Power Score calculation formula:
$$\text{Power Score} = \sum(\text{Attribute Value} \times \text{Weight}) + (\text{Level} \times 20) + \text{Equipped gear bonus}$$
- Attribute weights are configurable to support future balancing (e.g. `discipline` = 12, `knowledge` = 11, `strength` = 10).
- Ranks (E to Monarch) are determined dynamically based on the Power Score.

## Consequences
- Dynamic rank shifts happen in real time when equipment is geared or stats are spent.
- Easy to tune the game balance by modifying configurations in `power_engine.py`.
