# UpliftPal Operability

This document covers the operational assumptions behind the public reference service and the production constraints that still matter, even in a stripped-down repo.

## Operational Model

- Production shape is `Cloudflare -> Nginx -> Gunicorn -> Flask`.
- Local development uses Flask directly for convenience, but production assumptions are multi-worker.
- Host bootstrap is script-driven through [`scripts/setup_ubuntu.sh`](../scripts/setup_ubuntu.sh).

## Configuration

- Runtime configuration is environment-driven through `.env`.
- The public repo includes a sanitized [README.md](../README.md) and environment template in [`.env.example`](../.env.example).
- Secrets and private deployment details should remain out of source control.

## Persistence and State

- Local verification persistence is SQLite.
- The public reference service uses the database for minimal audit data and readiness checks.
- Shared production state should be externalized instead of relying on worker-local memory.

Operational implication:
- In-memory caches are process-local under multi-worker Gunicorn and should not be treated as the source of truth.
- Durable or shared behavior should be based on the database or a shared cache, with Redis planned as the next step.

## Logging

- Log level is controlled by environment configuration.
- Audit events are stored in SQLite through [`app/audit.py`](../app/audit.py).
- Runtime logs should be rotated and shipped externally in production deployments.

## Background Tasks

- Database initialization is available through `python manage.py init-db`.
- Stack description for local verification is available through `python manage.py describe-stack`.

## Multi-Worker Considerations

- The app should be reasoned about as a multi-worker web service, not a single-process app.
- Process-local memory can diverge between Gunicorn workers.
- SQLite reduces that divergence for local reference data, but it does not replace a shared distributed cache.
- The target direction is Redis for shared cache and PostgreSQL for stronger persistence semantics.

That point is easy to miss in MVPs, so it is worth stating plainly: once requests are served by multiple workers, anything important needs to live outside process memory.

## Practical Production Guidance

- Treat Nginx and Gunicorn as the supported production entrypoint.
- Avoid introducing request-critical behavior that depends only on Python in-memory globals.
- Keep operational controls aligned with shared persistence, not worker-local state.
- Expose health and readiness endpoints that validate both process health and data-plane reachability.

## Planned Improvements

- PostgreSQL for primary persistence
- Redis-backed shared cache
- Centralized logs and metrics
- Explicit health and readiness endpoints
- Clearer separation between web requests and background jobs
