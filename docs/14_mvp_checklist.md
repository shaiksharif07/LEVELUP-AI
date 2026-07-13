# MVP Checklist: LEVELUP AI

This document establishes the launch requirements and success criteria for the LEVELUP AI MVP.

---

## 1. Backend Core (FastAPI)

- [ ] **Authentication**:
  - [ ] Password encryption using bcrypt.
  - [ ] JWT access token generation and validation.
  - [ ] Middleware to extract active user context from bearer headers.
- [ ] **Player Status**:
  - [ ] Retrieve stats and level coordinates.
  - [ ] Allocate stat points securely, verifying point pool balance.
- [ ] **Quest System**:
  - [ ] Core daily quest generator/seeder.
  - [ ] Endpoint to mark active quest components completed.
  - [ ] XP and Stat point reward engine.
  - [ ] Midnight reset checker to identify failures and trigger Penalty Quests.
- [ ] **Dungeons & Gates**:
  - [ ] Database list of dungeons mapped by Hunter Rank (E to S).
  - [ ] Active timer session initialization for gate raids.
- [ ] **Logging & Errors**:
  - [ ] Centralized structured logs for API access and errors.
  - [ ] Exception handlers returning uniform client-safe JSON errors.

---

## 2. Frontend Core (React & TS)

- [ ] **Aesthetics & Theme**:
  - [ ] Glow variables, neon blues, translucent glass styles in `index.css`.
  - [ ] Fonts configured (Outfit/Inter).
- [ ] **Authentication Views**:
  - [ ] Login screen with error feedbacks.
  - [ ] Registration page setting default level and base stat models.
- [ ] **Dashboard Screen**:
  - [ ] Blue translucent HUD design.
  - [ ] Current Hunter Rank and level gauges.
  - [ ] XP progress bar with smooth transition.
  - [ ] Distribution panel for Strength, Agility, Vitality, Intelligence, Sense.
- [ ] **Daily Quests Screen**:
  - [ ] Checklist displaying active goals (e.g. 100 pushups, 100 situps).
  - [ ] Action buttons to complete tasks.
- [ ] **Gate directory (Dungeons)**:
  - [ ] List available dungeons based on current player rank.
  - [ ] Active dungeon raid view with countdown timer and finish triggers.
- [ ] **Level Up Banner**:
  - [ ] Floating system prompt notifying player when a new level is achieved.

---

## 3. DevOps & Verification

- [ ] Local database connection through SQLAlchemy pool.
- [ ] Environment variables configured correctly (loaded via Pydantic).
- [ ] Automated tests covering XP math, password validation, and database updates.
- [ ] Clear walkthrough of user registration, quest completion, leveling up, and dungeon raiding.
