# System Architecture: LEVELUP AI

This document defines the production-grade architecture of LEVELUP AI, utilizing **Clean Architecture** patterns for core application layers and a modern cloud topology to ensure reliability, scalability, and observability.

---

## 1. Production Topology

The infrastructure segregates components by runtime characteristics, using Redis for caching and task brokerage, and Celery for asynchronous operations.

```mermaid
graph TD
    subgraph Client Layer
        React[React + TS Client]
    end

    subgraph Edge Layer
        CDN[CDN / Cloudflare]
        LB[Nginx Reverse Proxy / Load Balancer]
    end

    subgraph Application Cluster
        FastAPI[FastAPI Server Pools]
        Workers[Celery Background Workers]
    end

    subgraph AI/ML Layer
        LLM[AI API / Gemini]
        ML[Local ML Engine / PyTorch Inference]
    end

    subgraph Storage & Cache
        DB[(PostgreSQL Database)]
        Cache[(Redis Cache / Broker)]
        S3[(S3 Object Storage)]
    end

    subgraph Observability
        Prom[Prometheus Collector]
        Graf[Grafana Dashboards]
    end

    %% Flow lines
    React -->|HTTPS| CDN
    CDN -->|Forward| LB
    LB -->|Reverse Proxy| FastAPI
    FastAPI -->|JWT & Session Validation| Cache
    FastAPI -->|Query / Mutate| DB
    FastAPI -->|Task Publish| Cache
    Cache -->|Task Consume| Workers
    Workers -->|Write Results| DB
    Workers -->|Save Media| S3
    FastAPI -->|Inference Call| ML
    Workers -->|Generate Quest| LLM
    FastAPI -->|Scrape Metrics| Prom
    Prom -->|Visualize| Graf
```

---

## 2. Clean Architecture & FastAPI Layers

The backend follows the dependency inversion principle: outer layers (infrastructure, database, frameworks) depend on inner layers (business rules, domain entities).

```
┌────────────────────────────────────────────────────────┐
│                   API Layer (FastAPI)                  │
│  - Routers, Request/Response Serialization (Pydantic)  │
│  - Middleware (CORS, Rate Limiting, Exception Handling)│
└───────────┬────────────────────────────────────────────┘
            │
            ▼
┌────────────────────────────────────────────────────────┐
│                  Service Layer (Use Cases)             │
│  - Core business logic (XP allocation, Rank updates)   │
│  - Interactor workflows, Auth flows, Task publishers   │
└───────────┬────────────────────────────────────────────┘
            │
            ▼
┌────────────────────────────────────────────────────────┐
│                Repository Layer / ORM                  │
│  - SQLAlchemy models and query handlers                │
│  - Connection pool interfaces                          │
└───────────┬────────────────────────────────────────────┘
            │
            ▼
┌────────────────────────────────────────────────────────┐
│                  Domain Models                         │
│  - Pure Python entities and business formulas          │
└────────────────────────────────────────────────────────┘
```

---

## 3. React Frontend Architecture

The frontend uses a modular React structure with localized states and single-responsibility components:

* **Presentation Layer**: Functional components utilizing pure CSS variables for the Solo Leveling HUD neon styling.
* **Context/State Providers**: Global state scopes for Authentication details, Alert windows, and Realtime WebSocket notifications.
* **Hooks Layer**: Encapsulates network operations, caching (`React Query` or raw stateful hooks), and interaction logic.
* **Service Client**: HTTP adapter wrapping Axios with request/response interceptors to automatically attach credentials and parse backend validation errors.

---

## 4. Key Architectural Subsystems

### A. Authentication & Session Lifespans
- **Dual-Token System**: Short-lived JWT Access Token (30 mins) + Long-lived Session Token.
- **Session Revocation**: Redis acts as a token blocklist repository. When users sign out, their token ID is written to Redis with a Time-To-Live (TTL) matching the token's remaining validity duration.

### B. Redis & Background Workers (Celery)
- **Redis Functions**: Cache database responses, track API rate limits, and serve as the Celery task broker.
- **Background Tasks**:
  - **Daily Reset Checker**: Triggered nightly at `00:00:00` local time to check user compliance and spawn "Penalty Quests".
  - **Notification Dispatch**: Heavy SMTP (Email) and SMS payloads are offloaded to background queues.
  - **Report Generation**: Aggregating weekly fitness statistics.

### C. AI & ML Modules
- **AI Module (Quest Generator)**: Interfaces asynchronously via Celery with Gemini APIs to build highly customized, lore-friendly Solo Leveling daily quest challenges using player profiles.
- **ML Module (Dynamic Difficulty Adjustment)**: A lightweight Python service (e.g. using NumPy/PyTorch) that runs inference on a user's workout completion consistency to scale gate raid intensities dynamically.

### D. Realtime Notification System
- **WebSockets / Server-Sent Events (SSE)**: Established when the user logs in. Emits immediate alerts (e.g. "Gate Raid Complete!", "Level Up!", "New Penalty Quest Unlocked").
- **External Handlers**: Connects to email relays (SendGrid) and SMS gateways (Twilio).

### E. File Storage
- **S3 / MinIO**: Standard cloud storage bucket for profile pictures, and image attachments verifying quest/dungeon completion proof (e.g., photo of treadmill screen).
- **Security**: Direct frontend uploads use pre-signed URLs generated by FastAPI to avoid piping raw image binaries through the main app thread.

### F. Observability (Logging & Monitoring)
- **Logging**: Structured JSON formats using `structlog`. Tracks correlation IDs across threads, Celery tasks, and API requests.
- **Metrics (Prometheus)**: Exposes a `/metrics` route exporting API response latencies, active HTTP connection pools, active background worker loads, and system hardware loads.
- **Dashboards (Grafana)**: visual graphs of error spikes, system health, and active player levels.
- **Error Tracking**: Production integration with Sentry captures application runtime exceptions with full traces.
