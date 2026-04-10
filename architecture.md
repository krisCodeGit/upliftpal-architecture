# UpliftPal Architecture

This document describes the public architecture shape of the UpliftPal MVP as represented in this repository.

## System Diagram

```mermaid
flowchart TD
    U["User Browser / Mobile Safari / Chrome"] --> CF["Cloudflare"]
    CF --> NG["Nginx reverse proxy"]
    NG --> G["Gunicorn multi-worker app server"]
    G --> F["Flask application"]

    F --> DB["SQLite database (WAL mode)"]
    F --> FILE["File-based cache and logs"]
    F --> AI["External AI providers"]
    F --> OURA["Oura API"]

    subgraph App
        F --> W["Wealth blueprints"]
        F --> H["Health blueprints"]
        F --> S["Settings / admin tools"]
        F --> A["Auth / onboarding"]
    end
```

## Current Shape

- Edge and routing are expected to run through `Cloudflare -> Nginx -> Gunicorn -> Flask`.
- The Python app is a Flask application factory with multiple blueprints under [`app/blueprints`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/app/blueprints).
- Persistence is SQLite in MVP form, with WAL and busy-timeout pragmas configured in [`app/__init__.py`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/app/__init__.py).
- Logs and several cache artifacts are persisted on disk under [`logs/`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/logs).
- AI-backed desks and summaries call external providers through the app’s AI layer in [`app/ai.py`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/app/ai.py).
- Wearable sync currently integrates with Oura and can be pre-warmed through the CLI in [`manage.py`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/manage.py).

## Runtime Boundaries

- `Nginx` handles public HTTP termination and reverse proxy duties.
- `Gunicorn` provides multi-worker execution for production requests.
- `Flask` owns request handling, personalization, desk generation, and HTML/API responses.
- `SQLite` stores MVP relational data.
- `File cache` stores reusable AI payloads and other persisted artifacts that should survive process restarts.

## Design Principles

- Production assumptions matter more than single-process development convenience.
- Shared state should live in the database or a shared cache, not only in process memory.
- User-facing AI flows are designed to degrade to cached or reduced-output states rather than fail hard.
- The current stack is intentionally simple, with a migration path toward PostgreSQL, Redis, and stronger observability.

## Near-Term Evolution

- Replace file/shared-cache responsibilities with Redis.
- Move primary persistence from SQLite to PostgreSQL.
- Add explicit health/readiness endpoints and stronger metrics coverage.
- Isolate background and pre-warm jobs from the web worker path.
