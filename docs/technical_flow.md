## UpliftPal Technical Flow

This is a high-level walkthrough of what runs when someone hits `http://localhost:5000` in the current Flask MVP.

Environment configurations are in .env file under upliftpal_mvp. Each of those environment variables in .env are loaded into the Flask environment by app/config.py. And app/Config.py is invoked at first by app/_init_.py as the flask instance starts up.
In production ubuntu/Ec2 server, the gunicorn(wsgi.py is part of it) is auto started on reboot by /etc/systemd/system/upliftpal.service. That has the reference to the .env file to load environment variables. To reload it manually (without reboot) use  sudo systemctl daemon-reload followed by sudo systemctl restart upliftpal

For AI api calls on the Wealth page, specifically AI suggested values for Swing trades or Long Positions, its cached if anyone makes a call to it. If another user needs the same data within 30 mins, its fed from our cache rahter than a fresh API call. This keeps the system fast and save our API call costs. If the cache is older than 30 mins and a user calls this data, it pulls a fresh API call. For 0DTE Option trades we cant do that as it needs to be real-time always.

The system prompt for the dashboard chat is not defined in app/ai.py. That module only contains provider wrappers (chat_messages/chat_reply) that forward whatever messages you pass in without adding their own “You are…” text; see upliftpal_mvp/app/ai.py (lines 217-234).
The actual prompt used when someone types in the dashboard chat lives inside the Flask route pal_chat at upliftpal_mvp/app/__init__.py (lines 209-244). Lines 218-222 contain the multi-sentence system string that begins “You are UpliftPal, an energetic AI co-pilot…”, and the rest of that block builds the chat history before calling chat_messages.
system = (
            "You are UpliftPal, an energetic AI co-pilot inside the UpliftPal app, expert in investing, trading (including retail trading Options, Swings, Stocks), and fitness. Members split their time between the Wealth page (financial market tone, long-term portfolios, swing trades, 0DTE setups) and the Health page (mind/body visualization, macros, workouts, check-ins). "
            "Answer in warm, plain English. Keep replies action-biased with concrete levels, rituals, or next steps. Fitness cues should feel upbeat, fun, and encouraging. "
            "When asked for tickers, prices, levels, financial stats, or trade ideas, always pull the freshest info (today’s session by default, include extended trading hours in US if available) and state if data is stale. Prioritize market commentary and trade ideas around U.S. equities and ETFs, unless requested for another region. "
	     “When asked how to use the app, reference the 3-step rhythm: visualize the goal, review the plan (macros/workouts or the chosen Wealth lane), and use Pal for real-time support. "
        )


1. **Request hits Flask app factory setup**
   - Entrypoint: `manage.py` / `flask --app manage.py run`.
   - `create_app()` in `app/__init__.py` loads env vars, builds the Flask instance, sets up SQLAlchemy + LoginManager, then registers the `auth`, `wealth`, `health`, and `payments` blueprints.

2. **Root route dispatch**
   - The `/` endpoint is defined inside `create_app()` and renders `templates/index.html`.
   - This template pulls shared layout from `templates/base.html` (nav bar, CSS/JS, flashed messages).

3. **Homepage render stack**
   - `base.html` loads Bootstrap 5 and the custom theme (`static/css/main.css`) plus `static/js/main.js`.
   - `index.html` (hero, CTA, marketing copy) is hydrated with `current_user` info for conditional CTAs.

4. **Static assets and JS**
   - `main.css` handles the retro dark theme, hero spotlight, dashboard cards, etc.
   - `main.js` initializes async helpers on DOM ready (AI ideas board, macros, meal lab, transformation previews) for other pages. On the home route, it mostly idles but still loads.

5. **User navigation next steps**
   - If the user clicks “Get started” or “Log in`, requests go to `auth` blueprint routes defined in `app/blueprints/auth/routes.py`, which render WTForm-driven templates (`auth/forms.py` describes the forms).
   - If they’re already authenticated, the home page offers a shortcut to `/dashboard`, which is also defined in `create_app()` and renders `templates/dashboard.html`.

6. **Downstream flows (Wealth/Health)**
   - When users hop into `/wealth` or `/health`, their requests are served by `app/blueprints/wealth/routes.py` or `app/blueprints/health/routes.py`.
   - Those routes call into `app/ai.py` (Agentic AI helpers) and supporting service modules to populate the templates. A lot of that data is now fetched asynchronously via `static/js/main.js` to keep the UX responsive.

> In short: browser → Flask app factory → `index` route → `index.html` → shared assets, then deeper blueprints handle the AI-heavy experiences. Use this doc as a quick “first request” map when onboarding contributors.


**Blue Prints & AI Agents**
Blueprints are just Flask’s structural tool for organizing code—they don’t make decisions or call APIs on their own. They’re more like folders of endpoints wired together.

The “agents” in this app live inside app/ai.py: those functions call OpenAI to generate trade ideas, workouts, meal analysis, transformation previews, etc. The blueprints simply expose routes (/wealth, /health) that use those Agentic AI helpers. So: blueprints = organization; agents = AI brains doing the actual thinking.
