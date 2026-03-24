# UpliftPal MVP (Ec2(64bit(x86)AMI,Ubuntu), Gunicorn(Flask),Nginx, SQLite/Supabase)

Quick start:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python manage.py init-db
flask --app app run --debug
```

### Dashboard chat context

Set `CHAT_CONTEXT_MESSAGES` in `.env` to control how many back-and-forth turns (default `0`, i.e., off) the dashboard chat keeps per member session. Any positive number turns on lightweight memory; keep it at `0` (or leave it undefined) to minimize token usage. The last N turns live in the signed Flask session so every worker sees the same context without extra infrastructure; clearing cookies or logging out resets the memory.

### Cache tuning

Cache TTLs live in `.env` and are expressed in seconds. Set a value to `0` to disable caching for that area.

- `OPTIONS_DESK_CACHE` / `OPTIONS_DESK_CACHE_AFTER_HOURS`: options desk (0DTE) payload + levels.
- `SWING_DESK_CACHE`: swing watchlist suggestions and desk payloads.
- `INVESTMENT_DESK_CACHE`: long-term watchlist suggestions and desk payloads.
- `DASHBOARD_WEALTH_CARD_CACHE` / `DASHBOARD_HEALTH_CARD_CACHE`: dashboard cards.
- `DASHBOARD_WEALTH_OFF_HOURS_NOTE_CACHE`: dashboard wealth off-hours headline notice.

### Wealth off-hours controls

Reference behavior for Dashboard Wealth and Wealth page off-hours handling lives in `docs/wealth_dashboard_off_hours_controls.md`.

### Customer support playbooks

Reference onboarding copy for Pal lives in `docs/customer_support/pal_onboarding_playbook.md`. Update that doc whenever we tweak the 3-step experience so the dashboard FAQ + system prompts stay in sync.

## Agentic AI roadmap

UpliftPal already leans on OpenAI chat completions for market intel, workouts, and nutrition coaching. The next step is to plug into the official **OpenAI Agent Builder** and **Agent SDK** once they’re generally available for self-hosted apps. Currently they (and similar google Agent builer) are only available for remote Inference through their API's running on their cloud. That upgrade will let us:

- register dedicated Wealth + Health agents with plan-of-attack prompts inside Agent Builder
- call those agents from Flask via the Agent SDK (instead of plain chat completions) for better tool use, memory, and multi-step reasoning
- experiment with live actions (e.g., brokerage hooks, wearable data) while keeping today’s async UX in place

For now, the blueprint/AI modules are structured so we can swap the underlying client without touching templates or views when we’re ready to ship the Agent SDK integration.

Calling OpenAI’s Agent Builder agents still routes through OpenAI’s API, so network latency and model thinking time are basically the same as calling openAI chat today—sometimes a bit longer because the agent chain does more reasoning/tooling under the hood. The win isn’t raw speed; it’s better structure (built‑in tools, memory, reusability) so we can offload more complex workflows to OpenAI. If we need faster responses, we’d focus on caching, streaming partial results, or tuning the prompts/models—not just swapping the endpoint.
