# UpliftPal Platform

UpliftPal is a cloud-native AI application that delivers real-time decision support across financial markets and personal performance.

This repository provides a public engineering snapshot of the platform, focused on system architecture, deployment model, and production-oriented reliability practices.

## Architecture

The system is designed as a lightweight, production-oriented service stack:

- Nginx reverse proxy for request handling
- Gunicorn application server for process management
- Flask-based Python services for application logic
- SQLite for MVP persistence (migrating to PostgreSQL)
- File-based caching and logs (migrating to Redis + centralized logging)
- Deployed on AWS EC2 (Ubuntu)

Future evolution includes externalized state, distributed caching, and containerized deployment.

```mermaid
flowchart LR
    U["Browser / Mobile Web"] --> CF["Cloudflare"]
    CF --> NG["Nginx"]
    NG --> G["Gunicorn"]
    G --> F["Flask App"]
    F --> SQL["SQLite (MVP)"]
    F --> FC["File Cache + Logs"]
    F --> AI["AI Providers"]
    F --> O["Oura API"]
```

Further reading:
- [architecture.md](docs/architecture.md)
- [operability.md](docs/operability.md)
## Reliability and Operability

The platform is built with production reliability in mind:

- Separation of concerns between proxy, application, and data layers
- Environment-driven configuration via `.env`
- Structured logging and persistent log artifacts
- Bootstrap scripts for repeatable infrastructure setup
- Designed for extension to health checks, observability, and autoscaling

Planned enhancements:
- Health and readiness endpoints
- Centralized logging and metrics
- Redis-backed shared cache
- PostgreSQL migration
- Containerized deployment (Docker/Kubernetes)

## Local Development

To run the application locally:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python manage.py init-db
flask --app manage:app run --debug
```

Ensure required environment variables are configured via `.env` before running the application.

## Deployment Shape

High-level production request path:

Cloudflare → AWS EC2 → Nginx → Gunicorn → Flask

The application is designed to run behind a production-grade application server and reverse proxy. Local development uses Flask for convenience, but production assumes multi-worker execution via Gunicorn.

## Engineering Notes

- Application state should not rely on in-memory structures across requests
- Shared state should be persisted via database or external cache
- Logging and artifacts are persisted for traceability and debugging
- Configuration is environment-driven and externalized from code

## Roadmap

- PostgreSQL migration for production-grade persistence
- Redis-based shared caching
- Improved observability and metrics
- Containerized deployment (Docker/Kubernetes)
- Background job isolation and scaling

## Notes

This public repository is a sanitized engineering representation of the platform and does not include production secrets, proprietary data, or private application components.
