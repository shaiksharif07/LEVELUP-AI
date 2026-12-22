# REST API Integration Guide — LEVELUP AI (Release 2 / Sprint 6)

This guide describes how to integrate with the **LEVELUP AI** REST API, including **Sprint 6 Module 6: Enterprise Inventory & Equipment 2.0**.

---

## 1. Base URL & Authentication

- **Base URL**: `http://localhost:8000/api/v1`
- **Authentication**: HTTP Bearer JWT Access Token in HTTP header:
  `Authorization: Bearer <access_token>`

---

## 2. Standardized Response Envelope (Sprint 6)

All new Sprint 6 endpoints return a consistent envelope:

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
- `POST /api/v1/inventory/items/{item_id}/repair` — Repair durability (rejects full-durability with `409` and insufficient gold with `422`)
- `POST /api/v1/inventory/items/{item_id}/favorite` — Toggle favorite flag
- `POST /api/v1/inventory/items/{item_id}/lock` — Toggle lock flag
- `GET /api/v1/inventory/capacity` — Slot capacity summary
- `GET /api/v1/inventory/weight` — Total weight and encumbrance penalties
- `GET /api/v1/inventory/search?q=` — Keyword and attribute search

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

---

## 4. Database Migrations & Deployment Notes

- **Alembic Baseline:** Run `alembic upgrade head` from `backend/` (revision `0001_initial_schema`, 44 tables including `loot_claims`).
- **Scheduler:** Disabled by default (`ENABLE_SCHEDULER=false`) to prevent duplicate jobs across multi-worker API deployments. Enable on exactly one worker process.
- **Security:** Production/staging startup fails fast if `JWT_SECRET_KEY` is missing, shorter than 32 characters, or matches a known default.

---

## 4. OpenAPI Interactive Documentation

When running in development mode (`DEBUG=True`), interactive documentation is available at:
- **Swagger UI**: `http://localhost:8000/docs`
- **ReDoc**: `http://localhost:8000/redoc`
- **OpenAPI JSON Spec**: `http://localhost:8000/openapi.json`
