# UpliftPal Architecture

This document explains the architecture shape we are comfortable sharing publicly in this repository.

## System Diagram

```mermaid
flowchart TD
    U["User Browser / Mobile Safari / Chrome"] --> CF["Cloudflare"]
    CF --> NG["Nginx reverse proxy"]
    NG --> G["Gunicorn multi-worker app server"]
    G --> F["Flask application layer"]

    MD["Real-Time Market Data"] --> PG["Pal Guru / Intelligence Layer"]
    TV["TradingView Pine Script Interoperability"] --> PG
    WD["Wearable Data Streams"] --> PG
    PG --> F

    F --> DB["Database"]
    F --> LOG["Structured logs"]
    F --> AUDIT["Audit events"]
```

## Current Shape

- Edge and routing are expected to run through `Cloudflare -> Nginx -> Gunicorn -> Flask`.
- The Python app is a Flask application shell defined in [`app/__init__.py`](../app/__init__.py).
- The public service exposes a root endpoint, `healthz`, `readyz`, and an architecture summary in [`app/routes.py`](../app/routes.py).
- Persistence is represented through a database-backed example, with initialization exposed in [`manage.py`](../manage.py).
- Audit logging is demonstrated through a generic helper in [`app/audit.py`](../app/audit.py).
- AI-assisted coordination in the broader platform is supported by Pal Guru, UpliftPal's proprietary intelligence and orchestration layer; only the surrounding architecture is described here.
- The platform is also designed to incorporate real-time market data inputs, TradingView Pine Script interoperability, and wearable data streams where they materially deepen decision intelligence and physiological context.

This is not meant to model every internal component. It is a focused public slice that shows the deployment shape, service boundaries, and reliability patterns that matter most.

## Runtime Boundaries

- `Nginx` handles public HTTP termination and reverse proxy duties.
- `Gunicorn` provides multi-worker execution for production requests.
- `Flask` owns request handling, health signaling, and the public application shell.
- `Database` represents persisted application state.
- `Logs` capture runtime diagnostics and audit traces.

## Design Principles

- Production assumptions matter more than single-process development convenience.
- Shared state should live in the database or a shared cache, not only in process memory.
- Public examples should demonstrate boundaries and reliability, not proprietary product behavior.
- The current stack is intentionally concise, with a migration path toward PostgreSQL, Redis, and stronger observability.

## Near-Term Evolution

- Replace local-only state examples with Redis-backed shared cache patterns.
- Move primary persistence toward PostgreSQL-backed production infrastructure.
- Add stronger metrics coverage around health and readiness.
- Add more operability examples where they clarify the architecture.
