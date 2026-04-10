# UpliftPal Operability

This document summarizes how the public MVP is intended to be operated and what constraints matter in production.

## Operational Model

- Production shape is `Cloudflare -> Nginx -> Gunicorn -> Flask`.
- Local development uses Flask directly for convenience, but production assumptions are multi-worker.
- Host bootstrap is currently script-driven through [`scripts/setup_ubuntu.sh`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/scripts/setup_ubuntu.sh).

## Configuration

- Runtime configuration is environment-driven through `.env`.
- The public repo includes a sanitized [`README.md`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/README.md); local-only setup notes remain in `README_local.md`.
- Secrets, provider keys, and private deployment details should remain out of source control.

## Persistence and State

- Primary MVP persistence is SQLite.
- SQLite is configured with WAL mode, `synchronous=NORMAL`, and a busy timeout in [`app/__init__.py`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/app/__init__.py).
- Some AI and desk payloads are also persisted through file-backed cache artifacts under [`logs/`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/logs).

Operational implication:
- In-memory caches are process-local under multi-worker Gunicorn and should not be treated as the source of truth.
- Durable or shared behavior should be based on SQLite or file/shared cache, with Redis planned as the next step.

## Logging

- File logging is configured through the app factory and writes to `logs/app.log` when enabled.
- Log level is controlled by environment configuration.
- Rotating log files are used to keep disk growth bounded.

## AI and External Dependencies

- Wealth and health flows rely on external AI providers via [`app/ai.py`](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/app/ai.py).
- Some health flows also depend on Oura data.
- Operationally, external-provider failures should fall back to cached or reduced-output states where possible.

## Background / Pre-Warm Tasks

- Database initialization is available through `python manage.py init-db`.
- Oura pre-warm is available through `flask --app manage:app sync-oura`.
- Admin-facing preload actions are present in the settings/admin flow and are designed to preserve prior cache when fresh generation fails quality checks.

## Multi-Worker Considerations

- The app should be reasoned about as a multi-worker web service, not a single-process app.
- Process-local memory can diverge between Gunicorn workers.
- File-backed cache and SQLite reduce that divergence, but they do not fully replace a shared distributed cache.
- The target direction is Redis for shared cache and PostgreSQL for stronger persistence semantics.

## Practical Production Guidance

- Treat Nginx and Gunicorn as the supported production entrypoint.
- Avoid introducing request-critical behavior that depends only on Python in-memory globals.
- Keep cache invalidation and admin refresh tools aligned with shared persistence, not worker-local state.
- Prefer additive fallbacks over blank states for AI-backed surfaces, but avoid showing large empty sections when the higher-priority content is already present.

## Planned Improvements

- PostgreSQL for primary persistence
- Redis-backed shared cache
- Centralized logs and metrics
- Explicit health and readiness endpoints
- Clearer separation between web requests and background jobs
