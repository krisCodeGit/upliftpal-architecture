# UpliftPal MVP

UpliftPal is a Flask app running on AWS EC2 behind Nginx and Gunicorn.

Current MVP infrastructure:
- App server: Flask + Gunicorn
- Reverse proxy: Nginx
- Database: SQLite3 at `instance/upliftpal.db`
- Shared server-side cache/log artifacts: file-based under `logs/`
- Future direction: PostgreSQL for DB and Redis for shared cache

## Quick Start

From the `upliftpal_mvp` directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python manage.py init-db
flask --app manage:app run --debug
```

Then open the local Flask URL shown in the terminal.

## Ubuntu Bootstrap

For a fresh Ubuntu server, use:

```bash
bash scripts/setup_ubuntu.sh
```

That script now:
- installs required Ubuntu packages
- creates `.venv`
- installs Python dependencies
- creates `instance/` and `logs/`
- creates `.env` from `.env.example` if needed
- runs `python manage.py init-db`

It does not auto-create your Nginx or systemd config. Those remain an explicit deployment step.

## Local App Entry Point

The local Flask entrypoint is:

- [manage.py](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/manage.py)

That file creates the app with:

```python
app = create_app()
```

The app factory lives in:

- [app/__init__.py](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/app/__init__.py)

## Common Commands

Initialize or re-initialize the SQLite schema:

```bash
python manage.py init-db
```

Run the app locally:

```bash
flask --app manage:app run --debug
```

Run the Oura sync command manually:

```bash
flask --app manage:app sync-oura
```

## Production Shape

High-level production request path:

```text
Cloudflare -> AWS EC2 -> Nginx -> Gunicorn -> Flask
```

Important engineering assumption: production is not a single-threaded Flask dev server. Code changes should assume Gunicorn can run multiple workers/threads, so process-local memory is not shared across requests handled by different workers.

Practical rules:
- Use SQLite/SQLAlchemy or the shared file-backed cache under `logs/` for state that must be visible across workers.
- Treat in-memory dictionaries as per-worker speed caches only. They are acceptable for short-lived acceleration, but not as the source of truth for Admin refresh, user-visible freshness, or cross-user state.
- Admin preload/clear flows must update shared cache/state, not only a local process cache.
- When adding a response cache in Flask, key or invalidate it from shared state timestamps so another worker does not hide fresher shared content.

Typical production Gunicorn command:

```bash
gunicorn --bind 127.0.0.1:8000 manage:app
```

Then Nginx proxies public traffic to Gunicorn.

## Environment Configuration

Runtime configuration lives in:

- `.env`
- [app/config.py](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/app/config.py)

That includes:
- Flask secrets and app settings
- database URL
- Stripe / email settings
- AI model and API configuration
- cache TTL settings
- asset versioning
- wearable integration settings

## AI / Cache Notes

### Dashboard chat context

Set `CHAT_CONTEXT_MESSAGES` in `.env` to control how many back-and-forth turns the dashboard chat keeps per member session. The stored context lives in the signed Flask session.

### Cache tuning

Cache TTLs live in `.env` and are expressed in seconds. Set a value to `0` to disable caching for that area.

- `OPTIONS_DESK_CACHE`: options desk payload + levels
- `SWING_DESK_CACHE`: swings desk payloads
- `INVESTMENT_DESK_CACHE`: investments desk payloads
- `DASHBOARD_WEALTH_CARD_CACHE`: dashboard wealth card
- `DASHBOARD_HEALTH_CARD_CACHE`: dashboard health card
- `DASHBOARD_WEALTH_OFF_HOURS_NOTE_CACHE`: off-hours dashboard wealth notice

## Related Docs

- [docs/technical_flow.md](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/docs/technical_flow.md)
- [docs/ai_prompts_Dashboard_MarketPulse.md](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/docs/ai_prompts_Dashboard_MarketPulse.md)
- [docs/ai_prompts_WealthDesks.md](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/docs/ai_prompts_WealthDesks.md)
- [docs/ai_prompts_ImageEdits.md](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/docs/ai_prompts_ImageEdits.md)
- [docs/future_self_architecture.md](/Users/kris/Documents/Documents%20-%20Kris%E2%80%99s%20MacBook%20Pro/UpliftPal/upliftpal_mvp/docs/future_self_architecture.md)
