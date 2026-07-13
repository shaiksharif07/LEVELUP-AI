# API Contracts: LEVELUP AI

This document specifies the REST API endpoints, JSON request/response formats, and response status codes.

---

## 1. Base URL
All API requests are routed to:
```
http://localhost:8000/api/v1
```

---

## 2. Authentication API

### A. Register New Player
* **Endpoint**: `POST /auth/register`
* **Request Header**: `Content-Type: application/json`
* **Request Body**:
```json
{
  "username": "hunter_jinwoo",
  "email": "jinwoo@levelup.ai",
  "password": "SecurePassword123"
}
```
* **Success Response (201 Created)**:
```json
{
  "id": "e0a6d48c-7833-4f01-9ff4-2a62886a117b",
  "username": "hunter_jinwoo",
  "email": "jinwoo@levelup.ai",
  "level": 1,
  "rank": "E",
  "xp": 0,
  "xp_to_next_level": 100
}
```
* **Errors**: `400 Bad Request` (Email/Username already exists).

### B. Login Player
* **Endpoint**: `POST /auth/login`
* **Request Body**: OAuth2 Password Request Form (`username` or `email`, and `password`)
* **Success Response (200 OK)**:
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer"
}
```
* **Errors**: `401 Unauthorized` (Invalid credentials).

---

## 3. User & Stats API

### A. Retrieve Current Player Status
* **Endpoint**: `GET /users/me`
* **Request Header**: `Authorization: Bearer <token>`
* **Success Response (200 OK)**:
```json
{
  "id": "e0a6d48c-7833-4f01-9ff4-2a62886a117b",
  "username": "hunter_jinwoo",
  "email": "jinwoo@levelup.ai",
  "level": 1,
  "rank": "E",
  "xp": 45,
  "xp_to_next_level": 100,
  "stat_points": 5,
  "stats": {
    "strength": 10,
    "agility": 10,
    "vitality": 10,
    "intelligence": 10,
    "sense": 10
  }
}
```

### B. Allocate Stat Points
Assign points to raise core attributes.
* **Endpoint**: `POST /users/stats/allocate`
* **Request Header**: `Authorization: Bearer <token>`
* **Request Body**:
```json
{
  "strength": 2,
  "agility": 1,
  "vitality": 2,
  "intelligence": 0,
  "sense": 0
}
```
* **Success Response (200 OK)**:
```json
{
  "stat_points": 0,
  "stats": {
    "strength": 12,
    "agility": 11,
    "vitality": 12,
    "intelligence": 10,
    "sense": 10
  }
}
```
* **Errors**: `400 Bad Request` (Insufficient points allocated or total points exceed available).

---

## 4. Quests API

### A. List Active Daily Quests
* **Endpoint**: `GET /quests/daily`
* **Request Header**: `Authorization: Bearer <token>`
* **Success Response (200 OK)**:
```json
{
  "quests": [
    {
      "id": "7b0a7019-3ee2-4bf1-83d3-138beeb5c55a",
      "title": "Daily Quest: Preparations to become strong",
      "description": "Pushups 0/100, Situps 0/100, Squats 0/100, Running 0/10km",
      "quest_type": "DAILY",
      "xp_reward": 100,
      "stat_reward": "+1 Strength, +1 Agility, +1 Vitality",
      "is_completed": false,
      "created_at": "2026-07-13T00:00:00Z"
    }
  ]
}
```

### B. Complete Quest
* **Endpoint**: `POST /quests/{id}/complete`
* **Request Header**: `Authorization: Bearer <token>`
* **Success Response (200 OK)**:
```json
{
  "quest": {
    "id": "7b0a7019-3ee2-4bf1-83d3-138beeb5c55a",
    "title": "Daily Quest: Preparations to become strong",
    "is_completed": true,
    "completed_at": "2026-07-13T10:30:15Z"
  },
  "rewards": {
    "xp_gained": 100,
    "level_up": true,
    "new_level": 2,
    "stat_points_gained": 5
  }
}
```

---

## 5. Dungeons & Gates API

### A. List Accessible Gates
* **Endpoint**: `GET /dungeons`
* **Request Header**: `Authorization: Bearer <token>`
* **Success Response (200 OK)**:
```json
[
  {
    "id": "cb1c0d48-3566-4fbe-9b3b-85ffbc3b4e66",
    "title": "D-Rank Double Dungeon",
    "description": "Survive the giant stone statues. Requires 20 minutes of steady-state exercise.",
    "rank_requirement": "E",
    "time_limit_seconds": 1200,
    "xp_reward": 300,
    "boss_name": "God Statue"
  }
]
```

### B. Enter Dungeon / Start Raid
* **Endpoint**: `POST /dungeons/{id}/raid`
* **Request Header**: `Authorization: Bearer <token>`
* **Success Response (200 OK)**:
```json
{
  "raid_id": "c1f72922-9df6-48ee-8a9d-5eb423bf5b60",
  "dungeon_id": "cb1c0d48-3566-4fbe-9b3b-85ffbc3b4e66",
  "started_at": "2026-07-13T10:30:45Z",
  "expires_at": "2026-07-13T10:50:45Z"
}
```
