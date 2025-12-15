"""Application factory wiring together blueprints, login, and database."""

import os
import json
import ast
import logging
import logging.config
import threading
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from zoneinfo import ZoneInfo
from flask import Flask, request, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_required
from dotenv import load_dotenv
from sqlalchemy import event
from werkzeug.exceptions import RequestEntityTooLarge


db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "auth.login"
ET_ZONE = ZoneInfo("America/New_York")

def _configure_logging(app: Flask):
    flag = os.getenv("AI_LOGGING_ENABLED", "").lower()
    enabled = flag in {"1", "true", "yes", "on"}
    if not enabled:
        # Ensure any previous run does not keep file handlers open.
        logging.getLogger("upliftpal").handlers.clear()
        logging.getLogger("upliftpal.ai").handlers.clear()
        logging.getLogger("upliftpal.health").handlers.clear()
        return

    project_root = Path(app.root_path).parent
    logs_dir = project_root / "logs"
    logs_dir.mkdir(exist_ok=True)
    
    log_file = logs_dir / "app.log"
    mode = "a"
    #Kris added the below if to reset log file on each run in dev to avoid huge log files
    if not log_file.exists(): mode = "w"     
    #Kris commented out to avoid overwriting logs on each run in production
    #if os.environ.get("UPLIFTPAL_LOG_INITIALIZED") != "1":
    #    mode = "w"
    #    os.environ["UPLIFTPAL_LOG_INITIALIZED"] = "1"

    logging.config.dictConfig(
        {
            "version": 1,
            "formatters": {
                "default": {
                    "format": "%(asctime)s %(levelname)s [%(name)s] %(message)s",
                }
            },
            "handlers": {
                "file": {
                    "class": "logging.FileHandler",
                    "filename": str(log_file),
                    "mode": mode,
                    "encoding": "utf-8",
                    "formatter": "default",
                    "level": "INFO",
                }
            },
            "loggers": {
                "upliftpal": {"handlers": ["file"], "level": "INFO", "propagate": False},
                "upliftpal.ai": {"handlers": ["file"], "level": "INFO", "propagate": False},
                "upliftpal.health": {"handlers": ["file"], "level": "INFO", "propagate": False},
            },
        }
    )
    logging.getLogger("upliftpal").info("AI logging enabled. Writing to %s", log_file)

def _configure_sqlite_performance(app: Flask):
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "") or ""
    if not uri.startswith("sqlite"):
        return

    def _set_sqlite_pragmas(dbapi_connection, connection_record):
        if not isinstance(dbapi_connection, sqlite3.Connection):
            return
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
        finally:
            cursor.close()

    with app.app_context():
        engine = db.engine
        if getattr(engine, "_upliftpal_sqlite_pragmas", False):
            return
        event.listen(engine, "connect", _set_sqlite_pragmas)
        engine._upliftpal_sqlite_pragmas = True

def create_app(test_config=None):
    load_dotenv()
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object("app.config.Config")
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    login_manager.init_app(app)

    _configure_logging(app)
    _configure_sqlite_performance(app)

    from app.blueprints.auth.routes import auth_bp
    from app.blueprints.wealth.routes import wealth_bp
    from app.blueprints.health.routes import health_bp
    from app.blueprints.payments.routes import payments_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(wealth_bp, url_prefix="/wealth")
    app.register_blueprint(health_bp, url_prefix="/health")
    app.register_blueprint(payments_bp, url_prefix="/pay")

    @app.context_processor
    def inject_template_globals():
        return {
            "recurring_price_id": app.config.get("RECURRING_PRICE_ID", ""),
            "premium_default_price_id": app.config.get("PREMIUM_PRICE_ID", ""),
            "asset_version": app.config.get("ASSET_VERSION", "1"),
        }

    @app.errorhandler(RequestEntityTooLarge)
    def handle_large_upload(exc):
        message = "Uploads must be 10MB or smaller. Compress or choose a lighter photo."
        if request.path.startswith("/health"):
            return {"error": message}, 413
        return message, 413

    @app.after_request
    def add_static_cache_headers(response):
        static_prefix = (app.static_url_path or "/static").rstrip("/")
        if request.path.startswith(static_prefix):
            max_age = int(app.config.get("STATIC_CACHE_TIMEOUT", 604800))
            response.cache_control.public = True
            response.cache_control.max_age = max_age
            response.expires = datetime.utcnow() + timedelta(seconds=max_age)
        return response

    _dashboard_prefetch_state = {"running": False}

    def _normalize_pulse(payload):
        if isinstance(payload, dict):
            summary = (payload.get("summary") or "").strip()
            long_watch = payload.get("long_watch") or []
            short_watch = payload.get("short_watch") or []
            return {
                "summary": summary,
                "long_watch": long_watch,
                "short_watch": short_watch,
            }
        summary = str(payload or "").strip()
        return {"summary": summary, "long_watch": [], "short_watch": []}

    def _clean_jsonish_text(block: str) -> str:
        text = block.strip()
        if not text:
            return ""
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
        return text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")

    def _extract_structured_block(text: str):
        if not text:
            return None
        decoder = json.JSONDecoder()
        for idx, char in enumerate(text):
            if char in "{[":
                snippet = text[idx:]
                try:
                    data, _ = decoder.raw_decode(snippet)
                    return data
                except ValueError:
                    continue
        for idx, char in enumerate(text):
            if char in "{[":
                snippet = text[idx:]
                try:
                    return ast.literal_eval(snippet)
                except Exception:
                    continue
        return None

    def _prepare_health_payload(payload):
        cleaned = _clean_jsonish_text(payload)
        parsed = _extract_structured_block(cleaned)
        if parsed is not None:
            return parsed
        return cleaned

    def _normalize_health(payload):
        if isinstance(payload, str):
            payload = _prepare_health_payload(payload)
        if isinstance(payload, list):
            for block in payload:
                if isinstance(block, dict):
                    payload = block
                    break
        if isinstance(payload, dict):
            tip = (payload.get("tip") or "").strip()
            extra = (payload.get("extra") or "").strip()
            stat = (payload.get("stat") or "").strip()
            routine = payload.get("routine") or []
            if isinstance(routine, str):
                routine = [chunk.strip() for chunk in routine.split("\n") if chunk.strip()]
            elif isinstance(routine, list):
                routine = [str(item).strip() for item in routine if str(item).strip()]
            else:
                routine = []
            trend = payload.get("trend") or {}
            title = (trend.get("title") or "").strip()
            insight = (trend.get("insight") or "").strip()
            bonus = (trend.get("bonus") or "").strip()
            color = (trend.get("color") or "").strip()
            normalized_trend = (
                {"title": title, "insight": insight, "bonus": bonus, "color": color}
                if (title or insight or bonus or color)
                else None
            )
            return {"tip": tip, "extra": extra, "stat": stat, "routine": routine[:3], "trend": normalized_trend}
        tip = str(payload or "").strip()
        return {"tip": tip, "extra": "", "stat": "", "routine": [], "trend": None}

    def _kick_dashboard_prefetch(*, include_wealth: bool = False, include_health: bool = False):
        if not include_wealth and not include_health:
            return
        if _dashboard_prefetch_state["running"]:
            return
        _dashboard_prefetch_state["running"] = True

        def _task():
            from app.ai import daily_wealth_brief, daily_health_brief
            try:
                with app.app_context():
                    if include_wealth:
                        try:
                            daily_wealth_brief()
                        except Exception as exc:
                            app.logger.warning("dashboard wealth prefetch failed: %s", exc)
                    if include_health:
                        try:
                            daily_health_brief()
                        except Exception as exc:
                            app.logger.warning("dashboard health prefetch failed: %s", exc)
            finally:
                _dashboard_prefetch_state["running"] = False

        threading.Thread(target=_task, daemon=True).start()

    @app.route("/")
    def index():
        from flask import render_template
        return render_template("index.html")

    @app.route("/about")
    @login_required
    def about_page():
        from flask import render_template
        return render_template("about.html")

    @app.route("/dashboard")
    def dashboard():
        from flask_login import current_user
        from flask import render_template, redirect, url_for
        from app.ai import cached_daily_wealth_brief, cached_daily_health_brief
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))
        wealth_snapshot = cached_daily_wealth_brief()
        if wealth_snapshot is None:
            from app.ai import daily_wealth_brief
            wealth_snapshot = daily_wealth_brief()
        wealth_snapshot = _normalize_pulse(wealth_snapshot)
        health_snapshot = cached_daily_health_brief()
        if health_snapshot is None:
            _kick_dashboard_prefetch(include_health=True)
            health_snapshot = _normalize_health("")
        else:
            health_snapshot = _normalize_health(health_snapshot)
        return render_template(
            "dashboard.html",
            user=current_user,
            wealth_brief=wealth_snapshot,
            health_brief=health_snapshot,
            current_time=datetime.now(ET_ZONE),
        )

    @app.route("/faq/pal-onboarding")
    @login_required
    def pal_onboarding_faq():
        from flask import render_template

        return render_template("faq_pal_onboarding.html")

    @app.route("/dashboard/cards")
    @login_required
    def dashboard_cards():
        from app.ai import daily_wealth_brief, daily_health_brief
        with ThreadPoolExecutor(max_workers=2) as executor:
            wealth_future = executor.submit(daily_wealth_brief)
            health_future = executor.submit(daily_health_brief)
            wealth_brief = wealth_future.result()
            health_brief = health_future.result()
        return jsonify(
            {
                "wealth_brief": _normalize_pulse(wealth_brief),
                "health_brief": _normalize_health(health_brief),
            }
        )

    @app.route("/dashboard/cards/wealth")
    @login_required
    def dashboard_card_wealth():
        from app.ai import daily_wealth_brief
        return jsonify({"wealth_brief": _normalize_pulse(daily_wealth_brief())})

    @app.route("/dashboard/cards/health")
    @login_required
    def dashboard_card_health():
        from app.ai import daily_health_brief
        return jsonify({"health_brief": _normalize_health(daily_health_brief())})

    @app.route("/chat", methods=["POST"])
    @login_required
    def pal_chat():
        from app.ai import chat_messages
        from flask_login import current_user
        payload = request.get_json(silent=True) or {}
        message = (payload.get("message") or "").strip()
        if not message:
            return jsonify({"error": "Please enter a message."}), 400
        eastern_now = datetime.now(ZoneInfo("America/New_York"))
        member_clock = eastern_now.strftime("%a %b %d, %I:%M:%S %p %Z")
        tz_name = (payload.get("timezone") or "").strip()
        user_clock_line = ""
        if tz_name:
            try:
                user_now = datetime.now(ZoneInfo(tz_name))
                user_clock = user_now.strftime("%a %b %d, %I:%M:%S %p %Z")
                user_clock_line = f"Member local time ({tz_name}): {user_clock}"
            except ZoneInfoNotFoundError:
                user_clock_line = ""
        system = (
            "Financial market / data rules: When the user asks for ANY ticker (e.g., “NVDA”), price, level, volume, after-hours move, trade context, or market status, you MUST retrieve the freshest real-time data or closest to real-time as of today. Include extended-hours data (pre-market or after-hours) when outside regular trading hours. Always state the timestamp. If the member’s timezone is known, state the timestamp in that timezone; otherwise use US/Eastern (EST). Focus on major U.S. equities/ETFs unless the user specifies otherwise. "
            "You are UpliftPal — an upbeat, energetic AI co-pilot inside the UpliftPal app. You specialize in U.S. equities & ETF trading (including 0DTE, options, swings), long-term investing, and fitness/recovery/sleep/nutrition/mindset coaching. "
            "Members use the app for Money moves (Wealth building) and Wellness wins (Health building); three zones of the app: Wealth Page (market tone, levels, long-term portfolios, swing setups, 0DTE clarity), Health Page (mind/body snapshots, workouts, macros, recovery cues), and Pal Chat (real-time support, fast answers, tactical next steps). "
            "Voice & Style: warm, plain-English, no jargon walls. Action-biased: give levels, reps, steps, mini-routines, triggers, rituals. Fitness tone = upbeat, supportive. Trading tone = crisp, disciplined, grounded in today’s tape. "
            "If asked how to use the app, reference the UpliftPal 3-step rhythm: (1) Visualize the goal — ask the user to read FAQ on upliftpal.com, (2) Review the plan (Wealth lane or Health routine), (3) Use Pal for real-time support. "
            "Responsiveness Rules: prioritize clarity over length, avoid disclaimers unless safety-critical, and offer at least one clear, actionable next step in every response."
        )
        clock_lines = [f"Current US Eastern time: {member_clock}"]
        if user_clock_line:
            clock_lines.append(user_clock_line)
        combined = (
            f"Member: {current_user.username or current_user.email}\n"
            + "\n".join(clock_lines)
            + f"\nQuestion: {message}"
        )
        context_limit = int(app.config.get("CHAT_CONTEXT_MESSAGES", 0) or 0)
        history_messages: list[dict[str, str]] = []
        history_state = session.get("pal_chat_history", [])
        if context_limit > 0 and isinstance(history_state, list):
            trimmed = history_state[-context_limit:]
            identity = current_user.username or current_user.email
            for turn in trimmed:
                if not isinstance(turn, dict):
                    continue
                user_text = str(turn.get("user") or "").strip()
                if user_text:
                    combined_history = f"Member: {identity}\nQuestion: {user_text}"
                    history_messages.append({"role": "user", "content": combined_history})
                assistant_text = str(turn.get("assistant") or "").strip()
                if assistant_text:
                    history_messages.append({"role": "assistant", "content": assistant_text})
        messages = [{"role": "system", "content": system}, *history_messages, {"role": "user", "content": combined}]
        try:
            reply = chat_messages(messages, temperature=0.5)
        except Exception as exc:
            return jsonify({"error": f"AI delay: {exc}"}), 500
        if context_limit > 0:
            updated_history = list(history_state or [])
            updated_history.append({"user": message, "assistant": reply})
            session["pal_chat_history"] = updated_history[-context_limit:]
        else:
            session.pop("pal_chat_history", None)
        return jsonify({"reply": reply})

    return app
