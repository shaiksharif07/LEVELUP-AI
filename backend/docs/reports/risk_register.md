# Risk Register — LEVELUP AI v1.0.0-alpha

This document presents the risk matrix, mitigation strategies, and risk controls for **LEVELUP AI v1.0.0-alpha**.

---

## 1. Risk Matrix

| Risk ID | Category | Risk Description | Probability | Impact | Mitigation Strategy | Residual Risk |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **RISK-001** | Database | SQLite vs PostgreSQL behavior divergence in test vs production. | Low | Medium | Strict SQL standard usage in SQLAlchemy ORM; CI runs against PostgreSQL container. | Low |
| **RISK-002** | Security | Token interception via HTTP in non-TLS staging. | Low | High | Enforce HTTPS via TLS reverse proxy (Nginx/Traefik) in deployment. | Low |
| **RISK-003** | Operations | Worker task failure during background daily reset cron execution. | Low | Medium | Idempotent daily reset service allows safe re-run without duplicate quest assignments. | Low |

---

## 2. Certification

All identified operational and technical risks are effectively mitigated. Risk Control Gate: **PASS**.
