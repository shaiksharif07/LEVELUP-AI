# API Inventory Report — LEVELUP AI v1.0.0-alpha

This document presents the complete REST API endpoint inventory, OpenAPI schema validation, response envelope structures, and HTTP status code mappings for **LEVELUP AI v1.0.0-alpha**.

---

## 1. Executive Summary

- **Total API Endpoints**: 47
- **API Version**: `v1.0.0-alpha`
- **OpenAPI Spec Version**: OpenAPI 3.1.0
- **Validation Status**: **PASS (0 Schema Errors)**

---

## 2. API Endpoint Directory by Domain

### 2.1 Authentication (`/api/v1/auth`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/register` | Register a new player hunter profile | No | 201, 400, 422 |
| `POST` | `/api/v1/auth/login` | Authenticate credentials & issue JWT tokens | No | 200, 401, 422 |
| `POST` | `/api/v1/auth/refresh` | Refresh access token using secure refresh token | No | 200, 401, 422 |
| `POST` | `/api/v1/auth/logout` | Revoke session and logout user | Yes | 200, 401 |
| `POST` | `/api/v1/auth/verify-email` | Confirm email verification token | No | 200, 400 |
| `POST` | `/api/v1/auth/forgot-password` | Request password reset token email | No | 200, 422 |
| `POST` | `/api/v1/auth/reset-password` | Execute password reset via token | No | 200, 400 |

### 2.2 User Profile & Security Management (`/api/v1/users`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/users/me` | Retrieve authenticated user profile & stats | Yes | 200, 401 |
| `GET` | `/api/v1/users/admin-only` | Administrative RBAC verification endpoint | Yes (Admin) | 200, 403 |
| `GET` | `/api/v1/users/admin/security/dashboard` | Administrative Security Monitoring Dashboard | Yes (Admin) | 200, 403 |
| `POST` | `/api/v1/users/change-password` | Change user password securely | Yes | 200, 400, 401 |
| `GET` | `/api/v1/users/sessions` | List active hunter user sessions | Yes | 200, 401 |
| `DELETE` | `/api/v1/users/sessions/revoke-all` | Revoke all other active user sessions | Yes | 200, 401 |
| `DELETE` | `/api/v1/users/sessions/{session_id}` | Revoke specific session ID | Yes | 200, 404 |

### 2.3 Quest System (`/api/v1/quests`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/quests/generate` | Generate & assign daily/weekly/monthly quests | Yes | 200, 401 |
| `GET` | `/api/v1/quests` | List active quests for hunter | Yes | 200, 401 |
| `GET` | `/api/v1/quests/dashboard` | Retrieve quest dashboard completion metrics | Yes | 200, 401 |
| `GET` | `/api/v1/quests/history` | Retrieve archived quest history | Yes | 200, 401 |
| `GET` | `/api/v1/quests/{id}` | Retrieve specific quest details | Yes | 200, 404 |
| `POST` | `/api/v1/quests/{id}/accept` | Accept assigned quest | Yes | 200, 400 |
| `POST` | `/api/v1/quests/{id}/start` | Transition quest status to IN_PROGRESS | Yes | 200, 400 |
| `PATCH` | `/api/v1/quests/{id}/progress` | Update incremental quest progress | Yes | 200, 400 |
| `POST` | `/api/v1/quests/{id}/verify` | Verify quest objective completion requirements | Yes | 200, 400 |
| `POST` | `/api/v1/quests/{id}/reward` | Claim quest completion XP and Gold rewards | Yes | 200, 400 |
| `POST` | `/api/v1/quests/{id}/archive` | Archive completed or expired quest | Yes | 200, 400 |

### 2.4 Dungeon Combat (`/api/v1/dungeons`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/dungeons` | List active dungeon gate templates | Yes | 200, 401 |
| `GET` | `/api/v1/dungeons/raid/active` | Get currently active dungeon raid session | Yes | 200, 401 |
| `GET` | `/api/v1/dungeons/raid/history` | List historical dungeon raid sessions | Yes | 200, 401 |
| `POST` | `/api/v1/dungeons/raid/{instance_id}` | Initiate new dungeon raid instance | Yes | 201, 400, 403 |
| `POST` | `/api/v1/dungeons/raid/{raid_id}/complete` | Complete dungeon raid & process victory rewards | Yes | 200, 400 |

### 2.5 Hunter Attributes & Skills (`/api/v1/hunter`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/hunter/attributes` | Retrieve current hunter stat attribute values | Yes | 200, 401 |
| `POST` | `/api/v1/hunter/attributes/spend` | Allocate stat points into attributes | Yes | 200, 400 |
| `POST` | `/api/v1/hunter/skills/upgrade` | Unlock or upgrade skill level | Yes | 200, 400 |
| `POST` | `/api/v1/hunter/titles/equip` | Equip active hunter title | Yes | 200, 400 |
| `GET` | `/api/v1/hunter/dashboard` | Retrieve full hunter progression dashboard | Yes | 200, 401 |

### 2.6 Equipment & Inventory (`/api/v1/equipment`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/equipment/equip` | Equip weapon or armor item into slot | Yes | 200, 400 |
| `POST` | `/api/v1/equipment/unequip` | Unequip item back to inventory | Yes | 200, 400 |
| `GET` | `/api/v1/equipment/loadout` | Retrieve currently equipped items loadout | Yes | 200, 401 |
| `GET` | `/api/v1/equipment/items` | List hunter inventory items | Yes | 200, 401 |
| `POST` | `/api/v1/equipment/consumables/use` | Consume item (potion/elixir) for buff/heal | Yes | 200, 400 |

### 2.7 Progression & Combat Stats (`/api/v1/progression`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/progression/process` | Process XP/Gold gain, triggering level-ups | Yes | 200, 400 |
| `GET` | `/api/v1/progression/stats` | Retrieve live calculated combat stats | Yes | 200, 401 |

### 2.8 System Health & Monitoring (`/health`)
| HTTP Method | Route Path | Summary / Description | Auth Required | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/health` | Primary health check (DB + Redis) | No | 200, 503 |
| `GET` | `/health/live` | Liveness probe endpoint | No | 200 |
| `GET` | `/health/ready` | Readiness probe endpoint | No | 200, 503 |
| `GET` | `/health/db` | Direct DB ping check | No | 200, 503 |
| `GET` | `/health/cache` | Direct Redis ping check | No | 200, 503 |

---

## 3. Standard Response Envelope Structure

```json
{
  "success": true,
  "data": { ... },
  "error": null,
  "request_id": "89f0fe6e-52e0-4300-9f58-46a0ea073878",
  "timestamp": "2026-08-04T19:55:59Z"
}
```

- API Validation Gate: **PASS**.
