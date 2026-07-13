# Security Architecture: LEVELUP AI

This document specifies the enterprise-grade security controls, cryptography standards, and defensive programming policies implemented across the LEVELUP AI ecosystem, following **OWASP Top 10** recommendations.

---

## 1. Cryptography & Authentication Lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor Client as React Client
    participant API as FastAPI Backend
    participant Redis as Redis Cache
    participant DB as PostgreSQL DB

    Client->>API: POST /auth/login (credentials)
    API->>DB: Query user & Verify Password (Argon2id)
    Note over API: Generate JWT Access Token (15m)<br/>& Cryptographic Refresh Token (7d)
    API->>DB: Store hashed Refresh Token
    API-->>Client: Return Access Token + Refresh Token (HTTPOnly Cookie)

    Note over Client: Requests protected route
    Client->>API: GET /users/me (Header: Bearer Access Token)
    API->>Redis: Check if Access Token is blocklisted
    Redis-->>API: Not Blocklisted
    API-->>Client: Return Status 200 (Success)
```

### A. JWT Access Tokens
- **Algorithm**: `HS256` (HMAC-SHA256) for local development; `RS256` (RSA Signature with SHA-256) in production using asymmetric keys.
- **Validity**: **15 minutes**.
- **Claims**:
  - `sub`: User ID (UUID).
  - `exp`: Expiration epoch timestamp.
  - `jti`: Unique token identifier for tracking.
  - `scopes`: Assigned permission groups (e.g. `user:read`, `admin:write`).

### B. Refresh Tokens
- **Format**: Cryptographically secure 256-bit random string generated via Python's `secrets` module.
- **Storage**: A SHA-256 hash of the refresh token is stored in the database. The raw token is returned to the client in an `HTTPOnly`, `Secure`, `SameSite=Strict` cookie to mitigate theft via Cross-Site Scripting (XSS).
- **Rotation (RTR)**: Upon utilization, the existing refresh token is invalidated, and a new token pair is issued.
- **Detection of Reuse**: If an invalidated refresh token is presented, the system assumes theft, instantly revoking all active refresh tokens associated with that user.

### C. Password Hashing
- **Algorithm**: **Argon2id** (winner of the Password Hashing Competition, OWASP recommended).
- **Parameters**:
  - Time Cost (`t`): `3` iterations
  - Memory Cost (`m`): `65536` KB (64 MiB)
  - Parallelism (`p`): `4` threads

---

## 2. Authorization (RBAC & Scope Guards)

Permissions are enforced using fine-grained scopes mapped to user roles:

| Role | Default Scopes | Description |
| :--- | :--- | :--- |
| **User (Player)** | `player:read`, `player:write` | Complete self-management, logging exercises, and gate raiding. |
| **Moderator** | `player:read`, `moderator:review` | Review workout proof updates and community tickets. |
| **Admin** | `*` (All Scopes) | Absolute resource access and configuration management. |

FastAPI decorators check the user scopes before entering controller execution:
```python
@router.post("/quests", dependencies=[Depends(RequireScope("admin:write"))])
def create_quest_template(quest: QuestCreateSchema):
    ...
```

---

## 3. Threat Mitigation (OWASP Defenses)

### A. SQL Injection (SQLi)
- **Prevention**: Absolute reliance on SQLAlchemy ORM parameterized queries.
- **Pydantic Validation**: Rigid type-casting forces query inputs into typed primitives (UUID, integers) before reaching DB adapters.

### B. Cross-Site Scripting (XSS)
- **React Escaping**: React automatically escapes rendering variables in JSX to prevent insertion of scripts.
- **Content Security Policy (CSP)**: Strict headers restrict scripting domains, prohibiting unapproved inline scripts.

### C. Cross-Site Request Forgery (CSRF)
- **Cookie Security**: Since refresh tokens are stored in cookies, endpoints validating cookies check custom headers (`X-CSRF-Token`) matching a value passed in the request body (Double-Submit Cookie pattern) or depend on the `SameSite=Strict` constraint.

### D. File Upload Security
- **Type Checking**: File types are validated using magic numbers (file headers) via `python-magic`, checking binary signatures rather than file extensions.
- **Detached Storage**: Files are renamed to randomly generated UUIDs, stripped of metadata (e.g. EXIF data), and stored in an isolated S3 bucket without public script execution permissions.
- **Size Limits**: Enforce maximum load thresholds (e.g. 5MB) inside Nginx and FastAPI middleware.

### E. Rate Limiting
- **Redis Token Bucket**: Protects high-risk endpoints (`/auth/login`, `/auth/register`, `/auth/reset-password`).
- **Thresholds**: Limit sign-in requests to 5 attempts per 5 minutes per IP address.

---

## 4. Server Security & Infrastructure

### A. Secrets Management
- Production credentials (keys, tokens, Postgres passwords) are **never** committed to version control.
- Secrets are fetched from AWS Secrets Manager or HashiCorp Vault during system bootstrap and injected into runtime environment variables.

### B. Encryption
- **Transit**: Enforce **TLS 1.3** on Nginx load balancers; fallback to TLS 1.2 is allowed, while TLS 1.0 and 1.1 are explicitly disabled.
- **At Rest**: PostgreSQL databases use AES-256 transparent data encryption (TDE) via AWS KMS.

### C. Secure Headers
Every server response includes security headers:
- `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`
- `X-Frame-Options: DENY`
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: s3.amazonaws.com;`

### D. Secure Auditing & Logging
- **Sanitization**: Log formatters automatically strip strings resembling passwords, cookies, or JWTs.
- **Audit Ledger**: A dedicated database table `audit_logs` records security events (e.g., failed logins, password resets, modifications to user roles) with immutable database triggers to prevent alterations.
