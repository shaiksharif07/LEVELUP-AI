# Gamification Engine: LEVELUP AI

This document defines the mathematical models, quest schemas, reward mechanisms, and penalty constraints of LEVELUP AI, drawing directly from the mechanics of *Solo Leveling*.

---

## 1. Core Progression Formulas

### A. Level Progression Formula
The experience points (XP) required to advance from the current level $L$ to level $L+1$ scales using a power-law growth curve:

$$\text{XP Required}(L) = \lfloor 100 \times L^{1.6} \rfloor$$

| Level ($L$) | XP to Next Level | Cumulative XP Required |
| :--- | :--- | :--- |
| 1 | 100 | 0 |
| 2 | 303 | 100 |
| 3 | 579 | 403 |
| 4 | 918 | 982 |
| 5 | 1,313 | 1,900 |
| 10 | 3,981 | 12,028 |

### B. XP Gain Formula
XP awarded for executing an action (quest, workout) is scaled by the player's current streak and difficulty parameters:

$$\text{XP Gained} = \lfloor \text{Base XP} \times \mu_{\text{streak}} \times \gamma_{\text{difficulty}} \rfloor$$

Where:
- $\mu_{\text{streak}}$ is the streak multiplier:
  $$\mu_{\text{streak}}(S) = 1.0 + \min\left(0.50, \, 0.05 \times S\right) \quad \text{($S$ = consecutive days completed)}$$
- $\gamma_{\text{difficulty}}$ is the dungeon/quest tier scalar:
  - E-Rank: $1.0$
  - D-Rank: $1.25$
  - C-Rank: $1.6$
  - B-Rank: $2.1$
  - A-Rank: $2.8$
  - S-Rank: $4.0$

---

## 2. Dynamic Difficulty Scaling

Quest objectives (reps, sets, durations) scale based on the player's core attributes (Strength, Agility, Vitality, Intelligence, Sense). This prevents tasks from becoming trivial.

$$\text{Scaled Target} = \lfloor \text{Base Target} \times \left(1 + \frac{A_{\text{focus}} - 10}{40}\right) \rfloor$$

*Example*: If a player's base daily pushup target is 100 reps, and their Strength attribute ($A_{\text{focus}}$) is increased to 30:
$$\text{Scaled Target} = \lfloor 100 \times \left(1 + \frac{30 - 10}{40}\right) \rfloor = 150 \text{ reps}$$

---

## 3. Quest Taxonomy

```mermaid
graph TD
    Quest[Quest Templates]
    Quest --> Daily[Daily: Daily Fitness Checklist]
    Quest --> Weekly[Weekly: Endurance Goals]
    Quest --> Boss[Boss Gates: Time-limited high effort]
    Quest --> Hidden[Hidden Quests: Unlockable triggers]

    Daily -->|Fail| Penalty[Penalty Quest: Survival Run]
```

### A. Daily Quests ("Preparations to become strong")
- **Standard Checklist**: Pushups (100), Situps (100), Squats (100), Running (10km).
- **Scale Behavior**: Reduces dynamically based on the player's historical consistency score.
- **Fail Boundary**: If incomplete by 23:59:59 local time, it is logged as a failure, locking normal app views and triggering the **Penalty System**.

### B. Weekly Quests
- **Objective**: Multi-day challenges (e.g. cumulative volume: lift 5,000 kg, run 50km, or read for 10 hours).
- **Rewards**: Large amounts of XP, Gold, and high-tier Dungeon Keys.

### C. Boss Quests (Dungeon Gates)
- **Objective**: Special timed challenges mimicking "Gate Raids". Requires entering an active raid timer.
- **Condition**: Must have a dungeon key matching the dungeon rank in the inventory.

### D. Hidden Quests
- **Trigger-based quests** unlocked when users exceed baseline metrics:
  - **"Overcoming Limits"**: Log double the target daily reps. Reward: Unlocks a hidden Title.
  - **"Early Riser"**: Complete the daily quest checklist before 08:00 AM three days in a row.

---

## 4. The Penalty System
In Solo Leveling, failure to complete the daily quest triggers a life-or-death penalty.

1. **Activation**: Triggered immediately at midnight if the active daily quest is not completed.
2. **Dashboard Lock**: The standard dashboard is replaced by the red **"Penalty Quest Warning"** window. All navigation links except the Penalty Tracker are disabled.
3. **Challenge**: The player must complete a high-intensity cardio task (e.g., Run 10km or walk 15,000 steps) within a **4-hour countdown**.
4. **Consequences**:
   - **Clear**: Dashboard unlocks, but streak count resets to 0 (no XP is awarded for the penalty workout).
   - **Failure**: The account is locked in a "Broken Gate State" for 24 hours, preventing all XP gains.

---

## 5. Economic & Reward Engine

### A. Coins (System Currency)
Players earn **Gold Coins** from quests and gates:
$$\text{Gold Gained} = \lfloor \text{Base Gold} \times \mu_{\text{streak}} \rfloor$$
Coins are used in the "System Shop" to purchase:
- **Dungeon Keys** (required to run Boss Quests).
- **Elixirs** (temporary multipliers: e.g. "Fatigue Potion" which gives double XP for the next 2 hours).

### B. Inventory Management
- Items are represented as objects in the `inventory` table.
- **Item Types**:
  - `KEY`: E-Rank, D-Rank, C-Rank keys.
  - `CONSUMABLE`: Health potions, double-XP elixirs.
  - `EQUIPMENT`: Visual cosmetic items or titles.

### C. Titles & Achievements
- **Titles**: Equipped titles grant passive stat bonuses (e.g. Title "The Wolf Slayer" grants `+2 Strength`).
- **Achievements**: Major career achievements (e.g. "S-Rank Status", "1,000,000 kg total volume lifted").

---

## 6. Skill Tree

Every **5 levels**, players earn **1 Skill Point**. Players can allocate these points into three main skill trees:

```
  ┌────────────────────────────────────────────────────────┐
  │                       SKILL TREES                      │
  ├────────────────────────────────────────────────────────┤
  │ 1. Warrior (Strength focus)                            │
  │    - Heavy Strike: increases strength workouts XP      │
  │    - Iron Skin: passive +5% Vitality bonus             │
  ├────────────────────────────────────────────────────────┤
  │ 2. Assassin (Agility focus)                            │
  │    - Sprint: decreases dungeon raid timers limits      │
  │    - Quick Reflexes: increases cardio activities XP    │
  ├────────────────────────────────────────────────────────┤
  │ 3. Mage (Intelligence/Sense focus)                     │
  │    - Focus: increases study/work duration multiplier   │
  │    - Mana Well: sleep metrics modifier                 │
  └────────────────────────────────────────────────────────┘
```
Each skill node has up to 5 levels of upgrades.
