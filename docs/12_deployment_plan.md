# Deployment Plan: LEVELUP AI

This document details the configuration for local containerized orchestration, environment configuration, database migrations, and production hosting pipelines.

---

## 1. Containerized Environments (Docker Compose)

For local development and staging validation, we configure a multi-container environment via `docker-compose.yml` to run the FastAPI app, the React static build, and a PostgreSQL database instance.

### Draft Docker Compose file:
```yaml
version: '3.8'

services:
  db:
    image: postgres:15-alpine
    container_name: levelup-db
    environment:
      POSTGRES_USER: levelup_user
      POSTGRES_PASSWORD: levelup_password
      POSTGRES_DB: levelup_db
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data

  backend:
    build: ./backend
    container_name: levelup-backend
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
    volumes:
      - ./backend:/code
    ports:
      - "8000:8000"
    environment:
      - DATABASE_URL=postgresql://levelup_user:levelup_password@db:5432/levelup_db
      - JWT_SECRET_KEY=SuperSecretJwtSigningKey987654321
    depends_on:
      - db

  frontend:
    build: ./frontend
    container_name: levelup-frontend
    ports:
      - "5173:5173"
    volumes:
      - ./frontend:/app
      - /app/node_modules
    depends_on:
      - backend

volumes:
  postgres_data:
```

---

## 2. Production Deployment Architecture

To scale LEVELUP AI globally, we decouple static assets from API runtime resources:

```
               ┌───────────────────────┐
               │    Cloudflare CDN     │ (HTTPS, SSL, Static react files)
               └───────────┬───────────┘
                           │ Requests API
                           ▼
               ┌───────────────────────┐
               │    Reverse Proxy      │ (Nginx Routing / SSL termination)
               └───────────┬───────────┘
                           │ Forwards
                           ▼
               ┌───────────────────────┐
               │  FastAPI (ECS/K8s)    │ (Auto-scaling backend containers)
               └───────────┬───────────┘
                           │ Read/Write
                           ▼
               ┌───────────────────────┐
               │   Managed PostgreSQL  │ (RDS with automated daily backups)
               └───────────────────────┘
```

### Infrastructure checklist:
1. **Frontend Hosting**: Deploy Vite build directory to a static host (Netlify, Vercel, or AWS S3 + CloudFront CDN) for latency reduction.
2. **Backend Hosting**: Deploy containerized FastAPI behind a secure reverse proxy (Nginx or Traefik) on AWS ECS or a standard VPS instance.
3. **Database Layer**: Utilize a managed PostgreSQL instance (e.g. AWS RDS or Supabase) with automatic backups, connection pooling, and disk encryption.
4. **SSL / TLS**: Enforce HTTPS connections using SSL certificates managed via Let's Encrypt or AWS Certificate Manager.
