# UpliftPal Platform

This repository contains a high-level, sanitized view of the UpliftPal platform architecture, focusing on system design, reliability, and deployment patterns. Proprietary application logic and private components are intentionally excluded.

The goal here is straightforward: share how the platform is shaped and operated without turning this repo into a public copy of the product.

Where AI-assisted coordination is referenced, that capability is anchored by Pal Guru, UpliftPal's proprietary intelligence and orchestration layer. Its implementation remains private.

The broader platform architecture is also designed to accommodate real-time market data feeds, TradingView Pine Script interoperability, and wearable integrations that support deeper physiology-informed decision intelligence.

## What Is Included

- Architecture and operability documentation
- A Flask application layer with health, readiness, and audit logging examples
- A sanitized environment template and Ubuntu bootstrap script
- Examples that show deployment, configuration, and persistence boundaries without exposing product logic

## What Is Excluded

- Product workflows, prompts, personalization logic, and scoring systems
- Private integrations, provider-routing strategy, and monetization logic
- Production secrets, runtime data, customer records, and internal assets

## Architecture

At a high level, the public architecture stack looks like this:

- Nginx reverse proxy for request handling
- Gunicorn application server for process management
- Flask-based Python services for the application layer
- Database-backed persistence
- Structured logs and environment-driven configuration
- Deployed on AWS EC2 (Ubuntu)

The public view is concise, but it still reflects the production concerns that matter: clear runtime boundaries, shared state, and a path to stronger infrastructure over time.

```mermaid
flowchart LR
    U["Browser / Mobile Web"] --> CF["Cloudflare"]
    CF --> NG["Nginx"]
    NG --> G["Gunicorn"]
    G --> F["Flask Application Layer"]
    F --> SQL["Database"]
    F --> LOG["Structured Logs"]
```

Further reading:
- [architecture.md](docs/architecture.md)
- [operability.md](docs/operability.md)
- [public-scope.md](docs/public-scope.md)

## Reliability and Operability

This repo emphasizes platform reliability, infrastructure boundaries, and deployment discipline.

- Separation of concerns between proxy, application, and data layers
- Environment-driven configuration via `.env`
- Health and readiness signaling
- Structured logging and audit examples
- Bootstrap scripts for repeatable infrastructure setup
- Room to extend into stronger health checks, observability, and autoscaling

Planned enhancements:
- Centralized logging and metrics
- Redis-backed shared cache
- PostgreSQL migration
- Containerized deployment (Docker/Kubernetes)

## Local Development

To run the public architecture example locally:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python manage.py init-db
flask --app manage:app run --debug
python -m unittest
```

If you want to run the example locally, fill in the small set of values in `.env` first.

## Deployment Shape

High-level production request path:

Cloudflare -> AWS EC2 -> Nginx -> Gunicorn -> Flask

Local development uses Flask for convenience. The production shape assumes Gunicorn behind Nginx, because that is where worker boundaries and shared-state concerns start to matter.

## Engineering Notes

- Application state should not rely on in-memory structures across requests
- Shared state should be persisted via database or external cache
- Health and readiness should be observable from outside the worker process
- Logging artifacts are persisted for traceability and debugging
- Configuration is environment-driven and externalized from code

## Roadmap

- PostgreSQL migration for production-grade persistence
- Redis-based shared caching
- Improved observability and metrics
- Containerized deployment (Docker/Kubernetes)
- Background job isolation and scaling

## Notes

This is a public architecture repository, not a mirror of the product codebase. If a file would expose how UpliftPal differentiates, monetizes, or handles customer data, it does not belong here.
