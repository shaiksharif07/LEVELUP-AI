# REST API Integration Guide — LEVELUP AI v1.0.0-alpha

This guide describes how to integrate with the **LEVELUP AI** REST API.

---

## 1. Base URL & Authentication

- **Base URL**: `http://localhost:8000/api/v1`
- **Authentication**: HTTP Bearer JWT Access Token in HTTP header:
  `Authorization: Bearer <access_token>`

---

## 2. Core Endpoints Overview

### 2.1 User Registration & Login
```http
POST /api/v1/auth/register
Content-Type: application/json

{
  "username": "jinwoo_sung",
  "email": "jinwoo@levelup.ai",
  "password": "SecurePassword123!"
}
```

```http
POST /api/v1/auth/login
Content-Type: application/x-www-form-urlencoded

username=jinwoo_sung&password=SecurePassword123!
```

### 2.2 Quest Progress & Reward Claiming
```http
POST /api/v1/quests/generate
Authorization: Bearer <access_token>
```

```http
PATCH /api/v1/quests/{id}/progress
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "increment": 100
}
```

```http
POST /api/v1/quests/{id}/reward
Authorization: Bearer <access_token>
```

---

## 3. OpenAPI Interactive Documentation

When running in development mode (`DEBUG=True`), interactive documentation is available at:
- **Swagger UI**: `http://localhost:8000/docs`
- **ReDoc**: `http://localhost:8000/redoc`
- **OpenAPI JSON Spec**: `http://localhost:8000/openapi.json`
