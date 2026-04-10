# UpliftPal Architecture

This document explains the architecture shape we are comfortable sharing publicly in this repository.

## System Diagram

```mermaid
flowchart TD
    U["User Browser / Mobile Safari / Chrome"] --> CF["Cloudflare"]
    CF --> NG["Nginx reverse proxy"]
    NG --> G["Gunicorn multi-worker app server"]
    G --> F["Flask reference service"]

    F --> DB["SQLite database"]
    F --> LOG["Structured logs"]
    F --> AUDIT["Audit events"]
```

## Current Shape

- Edge and routing are expected to run through `Cloudflare -> Nginx -> Gunicorn -> Flask`.
- The Python app is a minimal Flask application factory defined in [`app/__init__.py`](../app/__init__.py).
- The public service exposes a root endpoint, `healthz`, `readyz`, and an architecture summary in [`app/routes.py`](../app/routes.py).
- Persistence is SQLite for local reference data, with initialization exposed in [`manage.py`](../manage.py).
- Audit logging is demonstrated through a generic helper in [`app/audit.py`](../app/audit.py).

This is not meant to model every internal component. It is a deliberately small slice that shows the deployment shape, service boundaries, and a few reliability patterns.

## Runtime Boundaries

- `Nginx` handles public HTTP termination and reverse proxy duties.
- `Gunicorn` provides multi-worker execution for production requests.
- `Flask` owns request handling, health signaling, and public-safe example responses.
- `SQLite` stores minimal relational data used for local verification.
- `Logs` capture runtime diagnostics and audit traces.

## Design Principles

- Production assumptions matter more than single-process development convenience.
- Shared state should live in the database or a shared cache, not only in process memory.
- Public examples should demonstrate boundaries and reliability, not proprietary product behavior.
- The current stack is intentionally simple, with a migration path toward PostgreSQL, Redis, and stronger observability.

## Near-Term Evolution

- Replace local-only state examples with Redis-backed shared cache patterns.
- Move primary persistence from SQLite to PostgreSQL.
- Add stronger metrics coverage around health and readiness.
- Add more public-safe operability examples where they clarify the architecture.
