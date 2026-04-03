"""Application factory wiring together blueprints, login, and database."""

import os
import json
import ast
import re
import logging
import logging.handlers
import logging.config
import threading
import time
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import date, datetime, timedelta
from typing import Optional
from xml.sax.saxutils import escape as xml_escape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from zoneinfo import ZoneInfo
from flask import Flask, request, jsonify, session, Response, stream_with_context, redirect, url_for, make_response, current_app, flash, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_required, current_user, logout_user
from dotenv import load_dotenv
from sqlalchemy import event
from werkzeug.exceptions import RequestEntityTooLarge


db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "auth.login"
logger = logging.getLogger("upliftpal")
ET_ZONE = ZoneInfo("America/New_York")
_PAL_CHAT_HISTORY: dict[str, list[dict[str, str]]] = {}
_PAL_CHAT_LOCK = threading.Lock()
SITE_URL = "https://upliftpal.com"
VIDEO_LIBRARY = (
    {
        "slug": "wealth",
        "name": "UpliftPal Wealth Demo - Calm market clarity in seconds",
        "page_title": "UpliftPal Wealth Demo | Calm market clarity in seconds",
        "description": "See how UpliftPal delivers a calm market snapshot with signal, key levels, and one clear next step in seconds.",
        "filename": "video/video_upliftpal_wealth.mp4",
        "thumbnail_path": "img/video-thumb-wealth.png",
        "upload_date": "2026-03-07T00:00:00-05:00",
        "published_at": "2026-03-07T00:00:00-05:00",
        "duration": "PT6S",
        "duration_seconds": 6,
        "section_title": "Wealth demo",
        "eyebrow": "Markets",
        "summary_points": [
            "Shows the market snapshot experience in a lightweight, watchable format.",
            "Highlights how Pal reduces market noise into a single, calmer takeaway.",
            "Creates a dedicated crawlable watch page for video search eligibility.",
        ],
    },
    {
        "slug": "health",
        "name": "UpliftPal Health Demo - Fast wellness and transformation clarity",
        "page_title": "UpliftPal Health Demo | Fast wellness and transformation clarity",
        "description": "See how UpliftPal previews physique progress, wellness insights, and daily direction in a few seconds.",
        "filename": "video/video_upliftpal_health.mp4",
        "thumbnail_path": "img/video-thumb-health.png",
        "upload_date": "2026-03-07T00:00:00-05:00",
        "published_at": "2026-03-07T00:00:00-05:00",
        "duration": "PT6S",
        "duration_seconds": 6,
        "section_title": "Health demo",
        "eyebrow": "Wellness",
        "summary_points": [
            "Shows the future-physique and wellness positioning in a short product moment.",
            "Reinforces that UpliftPal connects health habits to fast daily clarity.",
            "Adds a dedicated watch page for the health experience instead of hiding it on the homepage.",
        ],
    },
)


def _build_video_catalog() -> list[dict[str, object]]:
    videos: list[dict[str, object]] = []
    for raw_video in VIDEO_LIBRARY:
        page_url = f"{SITE_URL}/videos/{raw_video['slug']}"
        content_url = f"{SITE_URL}/static/{raw_video['filename']}"
        thumbnail_url = f"{SITE_URL}/static/{raw_video['thumbnail_path']}"
        video = {
            **raw_video,
            "page_url": page_url,
            "content_url": content_url,
            "thumbnail_url": thumbnail_url,
        }
        videos.append(video)
    return videos


def _get_video_by_slug(slug: str) -> Optional[dict[str, object]]:
    for video in _build_video_catalog():
        if video["slug"] == slug:
            return video
    return None


def _build_video_schema(video: dict[str, object], *, include_main_entity: bool = False) -> dict[str, object]:
    schema = {
        "@context": "https://schema.org",
        "@type": "VideoObject",
        "name": video["name"],
        "description": video["description"],
        "thumbnailUrl": video["thumbnail_url"],
        "uploadDate": video["upload_date"],
        "duration": video["duration"],
        "contentUrl": video["content_url"],
        "url": video["page_url"],
        "publisher": {
            "@type": "Organization",
            "name": "UpliftPal",
            "logo": {
                "@type": "ImageObject",
                "url": f"{SITE_URL}/static/img/upliftpal_logo_entity_512.png",
            },
        },
        "potentialAction": {
            "@type": "WatchAction",
            "target": video["page_url"],
        },
    }
    if include_main_entity:
        schema["mainEntityOfPage"] = video["page_url"]
    return schema


def _build_video_collection_schema(videos: list[dict[str, object]]) -> list[dict[str, object]]:
    return [
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "UpliftPal video demos",
            "url": f"{SITE_URL}/videos",
            "description": "Short UpliftPal product videos for wealth and health use cases.",
        },
        {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": index,
                    "url": video["page_url"],
                    "name": video["name"],
                }
                for index, video in enumerate(videos, start=1)
            ],
        },
    ]

def _configure_logging(app: Flask):
    flag = os.getenv("APP_LOG_LEVEL", "").strip().lower()
    # Standard Python log levels: debug, info, warning, error, critical
    # "debug"   = most verbose (DEBUG+)  — poll details, variable values
    # "info"    = verbose (INFO+)        — all AI interactions, provider routing
    # "warning" = lightweight (WARNING+) — timeouts, fallbacks, retries
    # "error"   = minimal (ERROR+)       — only hard failures
    # "none"/empty = logging disabled
    level_map = {
        "debug": "DEBUG",
        "info": "INFO",
        "warning": "WARNING",
        "error": "ERROR",
        "critical": "CRITICAL",
        # Legacy aliases
        "true": "INFO", "1": "INFO", "yes": "INFO", "on": "INFO",
        "warn": "WARNING",
    }
    log_level = level_map.get(flag)
    if not log_level:
        # Disabled — ensure any previous run does not keep file handlers open.
        logging.getLogger("upliftpal").handlers.clear()
        logging.getLogger("upliftpal.ai").handlers.clear()
        logging.getLogger("upliftpal.health").handlers.clear()
        return

    project_root = Path(app.root_path).parent
    logs_dir = project_root / "logs"
    logs_dir.mkdir(exist_ok=True)

    log_file = logs_dir / "app.log"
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
                    "class": "logging.handlers.RotatingFileHandler",
                    "filename": str(log_file),
                    "mode": "a",
                    "encoding": "utf-8",
                    "formatter": "default",
                    "level": log_level,
                    "maxBytes": 5 * 1024 * 1024,
                    "backupCount": 3,
                }
            },
            "loggers": {
                "app": {"handlers": ["file"], "level": log_level, "propagate": False},
                "upliftpal": {"handlers": ["file"], "level": log_level, "propagate": False},
                "upliftpal.ai": {"handlers": ["file"], "level": log_level, "propagate": False},
                "upliftpal.health": {"handlers": ["file"], "level": log_level, "propagate": False},
            },
        }
    )
    logging.getLogger("upliftpal").info("AI logging enabled (level=%s). Writing to %s", log_level, log_file)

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

def _ensure_preference_schema(app: Flask) -> None:
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "") or ""
    if not uri.startswith("sqlite"):
        return
    with app.app_context():
        engine = db.engine
        conn = engine.raw_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='preference'")
            if not cursor.fetchone():
                return
            cursor.execute("PRAGMA table_info(preference)")
            columns = {row[1] for row in cursor.fetchall()}
            if "wealth_profile" not in columns:
                cursor.execute(
                    "ALTER TABLE preference ADD COLUMN wealth_profile VARCHAR(32) DEFAULT 'foundation'"
                )
                conn.commit()
            if "portfolio_capital" not in columns:
                cursor.execute("ALTER TABLE preference ADD COLUMN portfolio_capital FLOAT")
                conn.commit()
            if "risk_appetite" not in columns:
                cursor.execute("ALTER TABLE preference ADD COLUMN risk_appetite VARCHAR(32) DEFAULT ''")
                conn.commit()
            if "swing_capital" not in columns:
                cursor.execute("ALTER TABLE preference ADD COLUMN swing_capital FLOAT")
                conn.commit()
            if "swing_risk_level" not in columns:
                cursor.execute("ALTER TABLE preference ADD COLUMN swing_risk_level VARCHAR(32) DEFAULT ''")
                conn.commit()
        except Exception as exc:  # pragma: no cover - best-effort upgrade
            logger.warning("preference schema check failed: %s", exc)
        finally:
            try:
                cursor.close()
            except Exception:
                pass
            conn.close()

def _ensure_event_schema(app: Flask) -> None:
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "") or ""
    if not uri.startswith("sqlite"):
        return
    with app.app_context():
        engine = db.engine
        conn = engine.raw_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("CREATE TABLE IF NOT EXISTS events ("
                           "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                           "creator_user_id INTEGER NOT NULL,"
                           "is_official INTEGER DEFAULT 0,"
                           "status VARCHAR(16) DEFAULT 'pending',"
                           "title VARCHAR(200) NOT NULL,"
                           "starts_at DATETIME NOT NULL,"
                           "ends_at DATETIME,"
                           "type VARCHAR(16) DEFAULT 'in_person',"
                           "city VARCHAR(120) DEFAULT '',"
                           "venue VARCHAR(200) DEFAULT '',"
                           "lat REAL,"
                           "lng REAL,"
                           "category VARCHAR(24) DEFAULT 'other',"
                           "level VARCHAR(24) DEFAULT 'any',"
                           "capacity INTEGER,"
                           "description TEXT,"
                           "external_url VARCHAR(400),"
                           "cover_image_url VARCHAR(400),"
                           "created_at DATETIME NOT NULL,"
                           "updated_at DATETIME NOT NULL,"
                           "FOREIGN KEY(creator_user_id) REFERENCES user(id)"
                           ")")
            cursor.execute("CREATE TABLE IF NOT EXISTS event_rsvps ("
                           "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                           "event_id INTEGER NOT NULL,"
                           "user_id INTEGER NOT NULL,"
                           "status VARCHAR(16) DEFAULT 'going',"
                           "created_at DATETIME NOT NULL,"
                           "FOREIGN KEY(event_id) REFERENCES events(id),"
                           "FOREIGN KEY(user_id) REFERENCES user(id),"
                           "UNIQUE(event_id, user_id)"
                           ")")
            cursor.execute("CREATE TABLE IF NOT EXISTS event_reports ("
                           "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                           "event_id INTEGER NOT NULL,"
                           "reporter_user_id INTEGER NOT NULL,"
                           "reason VARCHAR(120) DEFAULT '',"
                           "notes TEXT,"
                           "created_at DATETIME NOT NULL,"
                           "resolved_at DATETIME,"
                           "status VARCHAR(16) DEFAULT 'open',"
                           "FOREIGN KEY(event_id) REFERENCES events(id),"
                           "FOREIGN KEY(reporter_user_id) REFERENCES user(id)"
                           ")")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_starts_at ON events (starts_at)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_city_starts_at ON events (city, starts_at)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_status_starts_at ON events (status, starts_at)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_event_rsvps_event_id ON event_rsvps (event_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_event_rsvps_user_id ON event_rsvps (user_id)")
            conn.commit()
        except Exception as exc:  # pragma: no cover - best-effort upgrade
            logger.warning("event schema check failed: %s", exc)
        finally:
            try:
                cursor.close()
            except Exception:
                pass
            conn.close()

def _ensure_user_schema(app: Flask) -> None:
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "") or ""
    if not uri.startswith("sqlite"):
        return
    with app.app_context():
        engine = db.engine
        conn = engine.raw_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='user'")
            if not cursor.fetchone():
                return
            cursor.execute("PRAGMA table_info(user)")
            columns = {row[1] for row in cursor.fetchall()}
            if "first_login_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN first_login_at DATETIME")
            if "last_login_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN last_login_at DATETIME")
            if "has_seen_first_look" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN has_seen_first_look BOOLEAN DEFAULT 0")
            if "page_interaction_count" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN page_interaction_count INTEGER DEFAULT 0")
            if "last_interaction_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN last_interaction_at DATETIME")
            if "visited_wealth_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN visited_wealth_at DATETIME")
            if "visited_health_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN visited_health_at DATETIME")
            if "is_deactivated" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN is_deactivated BOOLEAN DEFAULT 0")
            if "deactivated_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN deactivated_at DATETIME")
            if "delete_after" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN delete_after DATETIME")
            # Feature usage tracking columns (onboarding redesign)
            if "first_future_self_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN first_future_self_at DATETIME")
            if "first_future_wealth_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN first_future_wealth_at DATETIME")
            if "first_meal_snap_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN first_meal_snap_at DATETIME")
            if "first_mind_reset_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN first_mind_reset_at DATETIME")
            if "dashboard_onboarding_dismissed_at" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN dashboard_onboarding_dismissed_at DATETIME")
            if "nudge_dismissed_future_self" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN nudge_dismissed_future_self DATETIME")
            if "nudge_dismissed_future_wealth" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN nudge_dismissed_future_wealth DATETIME")
            if "nudge_dismissed_meal_snap" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN nudge_dismissed_meal_snap DATETIME")
            if "nudge_dismissed_mind_reset" not in columns:
                cursor.execute("ALTER TABLE user ADD COLUMN nudge_dismissed_mind_reset DATETIME")
            conn.commit()
        except Exception as exc:  # pragma: no cover - best-effort upgrade
            logger.warning("user schema check failed: %s", exc)
        finally:
            try:
                cursor.close()
            except Exception:
                pass
            conn.close()

def _ensure_admin_setting_schema(app: Flask) -> None:
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "") or ""
    if not uri.startswith("sqlite"):
        return
    with app.app_context():
        engine = db.engine
        conn = engine.raw_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='admin_setting'")
            if not cursor.fetchone():
                cursor.execute(
                    "CREATE TABLE IF NOT EXISTS admin_setting ("
                    "key VARCHAR(64) PRIMARY KEY, "
                    "value TEXT DEFAULT '', "
                    "updated_at DATETIME"
                    ")"
                )
                conn.commit()
                return
            cursor.execute("PRAGMA table_info(admin_setting)")
            columns = {row[1] for row in cursor.fetchall()}
            if "value" not in columns:
                cursor.execute("ALTER TABLE admin_setting ADD COLUMN value TEXT DEFAULT ''")
                conn.commit()
            if "updated_at" not in columns:
                cursor.execute("ALTER TABLE admin_setting ADD COLUMN updated_at DATETIME")
                conn.commit()
        except Exception as exc:  # pragma: no cover - best-effort upgrade
            logger.warning("admin setting schema check failed: %s", exc)
        finally:
            try:
                cursor.close()
            except Exception:
                pass
            conn.close()

def _ensure_wearable_schema(app: Flask) -> None:
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "") or ""
    if not uri.startswith("sqlite"):
        return
    with app.app_context():
        engine = db.engine
        conn = engine.raw_connection()
        try:
            cursor = conn.cursor()
            # Wearable connections table
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS wearable_connections ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "user_id INTEGER NOT NULL,"
                "provider VARCHAR(32) NOT NULL,"
                "access_token TEXT,"
                "refresh_token TEXT,"
                "token_expires_at DATETIME,"
                "connected_at DATETIME,"
                "last_sync_at DATETIME,"
                "is_active INTEGER DEFAULT 1,"
                "metadata_json TEXT DEFAULT '{}',"
                "FOREIGN KEY(user_id) REFERENCES user(id),"
                "UNIQUE(user_id, provider)"
                ")"
            )
            # Vitality signals table
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS vitality_signals ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "user_id INTEGER NOT NULL,"
                "date DATE NOT NULL,"
                "readiness_score INTEGER,"
                "sleep_score INTEGER,"
                "hrv_balance INTEGER,"
                "resting_hr REAL,"
                "stress_pct REAL,"
                "vitality_score INTEGER NOT NULL,"
                "vitality_tier VARCHAR(16) NOT NULL,"
                "edge_state VARCHAR(32) NOT NULL,"
                "source_provider VARCHAR(32) DEFAULT 'oura',"
                "created_at DATETIME NOT NULL,"
                "FOREIGN KEY(user_id) REFERENCES user(id),"
                "UNIQUE(user_id, date)"
                ")"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_vitality_user_date "
                "ON vitality_signals (user_id, date)"
            )
            # Add wearable preference columns if missing
            cursor.execute("PRAGMA table_info(preference)")
            columns = {row[1] for row in cursor.fetchall()}
            if "wearable_nudges_enabled" not in columns:
                cursor.execute(
                    "ALTER TABLE preference ADD COLUMN wearable_nudges_enabled INTEGER DEFAULT 1"
                )
            if "morning_declaration_enabled" not in columns:
                cursor.execute(
                    "ALTER TABLE preference ADD COLUMN morning_declaration_enabled INTEGER DEFAULT 1"
                )
            conn.commit()
        except Exception as exc:
            logger.warning("wearable schema check failed: %s", exc)
        finally:
            try:
                cursor.close()
            except Exception:
                pass
            conn.close()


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
    _ensure_preference_schema(app)
    _ensure_event_schema(app)
    _ensure_user_schema(app)
    _ensure_admin_setting_schema(app)
    _ensure_wearable_schema(app)

    from app.blueprints.auth.routes import auth_bp
    from app.blueprints.wealth.routes import wealth_bp
    from app.blueprints.wealth.api import wealth_api_bp
    from app.blueprints.health.routes import health_bp
    from app.blueprints.payments.routes import payments_bp
    from app.blueprints.onboarding.routes import onboarding_bp
    from app.blueprints.settings.routes import settings_bp
    from app.blueprints.events.routes import events_api_bp
    from app.blueprints.blog.routes import blog_bp
    from app.blueprints.wearables.routes import wearables_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(wealth_bp, url_prefix="/wealth")
    app.register_blueprint(health_bp, url_prefix="/health")
    app.register_blueprint(payments_bp, url_prefix="/pay")
    app.register_blueprint(onboarding_bp, url_prefix="/onboarding")
    app.register_blueprint(settings_bp)
    app.register_blueprint(events_api_bp, url_prefix="/api")
    app.register_blueprint(wealth_api_bp, url_prefix="/api")
    app.register_blueprint(blog_bp, url_prefix="/blog")
    app.register_blueprint(wearables_bp, url_prefix="/wearables")

    @app.context_processor
    def inject_template_globals():
        ctx = {
            "recurring_price_id": app.config.get("RECURRING_PRICE_ID", ""),
            "premium_default_price_id": app.config.get("PREMIUM_PRICE_ID", ""),
            "asset_version": app.config.get("ASSET_VERSION", "1"),
            "wealth_profile_enabled": True,
            "user_edge": None,
            "oura_syncing": False,
            "oura_no_ring_data": False,
        }
        # Inject Your Edge state for wearable-connected users
        if current_user.is_authenticated:
            try:
                from app.wearables.vitality import get_today_edge
                ctx["user_edge"] = get_today_edge(current_user)
                # If connected to Oura but no edge data yet, distinguish
                # between "data is syncing" and "ring hasn't been worn yet".
                if ctx["user_edge"] is None:
                    from app.models import WearableConnection, VitalitySignal
                    from datetime import datetime
                    connection = WearableConnection.query.filter_by(
                        user_id=current_user.id, is_active=True
                    ).first()
                    if connection is not None:
                        has_any_signal = VitalitySignal.query.filter_by(
                            user_id=current_user.id
                        ).first() is not None
                        if not has_any_signal:
                            # Recently connected but still zero data after
                            # initial sync had a chance to run — likely the
                            # ring hasn't been worn yet.
                            mins_since_connect = (
                                (datetime.utcnow() - connection.connected_at).total_seconds() / 60
                                if connection.connected_at else 0
                            )
                            if mins_since_connect > 5:
                                ctx["oura_no_ring_data"] = True
                            else:
                                ctx["oura_syncing"] = True
            except Exception:
                pass  # graceful degradation — no edge data
        return ctx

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

    @app.before_request
    def enforce_session_timeouts():
        if not current_user.is_authenticated:
            return None
        if request.path.startswith("/static") or request.path.startswith("/auth"):
            return None

        now_ts = int(time.time())
        inactivity_seconds = int(app.config.get("SESSION_INACTIVITY_DAYS", 3)) * 86400
        hard_timeout_seconds = int(app.config.get("SESSION_HARD_TIMEOUT_DAYS", 7)) * 86400

        login_ts_raw = session.get("auth_login_ts")
        last_seen_ts_raw = session.get("auth_last_seen_ts")
        try:
            login_ts = int(login_ts_raw) if login_ts_raw is not None else None
            last_seen_ts = int(last_seen_ts_raw) if last_seen_ts_raw is not None else None
        except (TypeError, ValueError):
            login_ts = None
            last_seen_ts = None

        # Backfill old sessions created before timeout tracking existed.
        if login_ts is None or last_seen_ts is None:
            session.permanent = True
            session["auth_login_ts"] = now_ts
            session["auth_last_seen_ts"] = now_ts
            return None

        exceeded_hard_timeout = (now_ts - login_ts) >= hard_timeout_seconds
        exceeded_inactivity = (now_ts - last_seen_ts) >= inactivity_seconds
        if exceeded_hard_timeout or exceeded_inactivity:
            logout_user()
            session.clear()
            message = "Session expired due to inactivity. Please log in again."
            if request.path.startswith("/api") or request.accept_mimetypes.best == "application/json":
                return jsonify({"error": message}), 401
            flash(message, "warning")
            return redirect(url_for("auth.login", next=request.full_path if request.query_string else request.path))

        activity_touch_seconds = int(app.config.get("SESSION_ACTIVITY_TOUCH_SECONDS", 300))
        if (now_ts - last_seen_ts) >= activity_touch_seconds:
            session["auth_last_seen_ts"] = now_ts
        session.permanent = True
        return None

    @app.before_request
    def track_page_interactions():
        if not current_user.is_authenticated:
            return None
        if request.method != "GET":
            return None
        if request.path.startswith("/static") or request.path.startswith("/api") or request.path.startswith("/auth"):
            return None
        if request.accept_mimetypes.best != "text/html":
            return None
        now = datetime.utcnow()
        changed = False
        if current_user.first_login_at:
            hours_since = (now - current_user.first_login_at).total_seconds() / 3600.0
            if hours_since <= 48:
                current_user.page_interaction_count = (current_user.page_interaction_count or 0) + 1
                changed = True
        if current_user.last_interaction_at is None or (now - current_user.last_interaction_at).total_seconds() > 30:
            current_user.last_interaction_at = now
            changed = True
        if changed:
            db.session.commit()
        return None

    def _normalize_pulse(payload):
        def _sanitize_ai_text(value: str) -> str:
            text = str(value or "")
            text = re.sub(r"\b(sonar|perplexity|openai)\b", "", text, flags=re.IGNORECASE)
            text = re.sub(r"\s{2,}", " ", text).strip()
            return text

        if isinstance(payload, str):
            raw = payload.strip()
            if raw.startswith("{") or raw.startswith("["):
                try:
                    parsed = json.loads(raw)
                    payload = parsed
                except Exception:
                    payload = raw
            if isinstance(payload, str) and "{" in payload and "}" in payload:
                try:
                    snippet = payload[payload.find("{") : payload.rfind("}") + 1]
                    payload = json.loads(snippet)
                except Exception:
                    payload = payload
        if isinstance(payload, dict):
            summary = (payload.get("summary") or "").strip()
            if summary.startswith("{") or summary.startswith("["):
                try:
                    parsed_summary = json.loads(summary)
                    payload = parsed_summary if isinstance(parsed_summary, dict) else payload
                except Exception:
                    pass
            if payload.get("pulse") or payload.get("topLong") or payload.get("topShort"):
                def _parse_watch(items):
                    entries = []
                    for item in items or []:
                        if not item:
                            continue
                        if isinstance(item, dict):
                            ticker = (item.get("ticker") or "").strip()
                            reason = (item.get("reason") or item.get("catalyst") or "").strip()
                        else:
                            text = str(item).strip()
                            if ":" in text:
                                ticker, reason = text.split(":", 1)
                                ticker = ticker.strip()
                                reason = reason.strip()
                            else:
                                ticker = text.strip()
                                reason = ""
                        if ticker:
                            entries.append({"ticker": ticker.upper(), "reason": _sanitize_ai_text(reason)})
                    return entries

                summary_text = (payload.get("pulse") or "").strip()
                summary_text = re.sub(r"\[\d+\]", "", summary_text).strip() if summary_text else summary_text
                summary_text = _sanitize_ai_text(summary_text)
                return {
                    "summary": summary_text,
                    "headline": "",
                    "what_happened": "",
                    "why_it_matters": "",
                    "today_step": "",
                    "learn": "",
                    "long_watch": _parse_watch(payload.get("topLong")),
                    "short_watch": _parse_watch(payload.get("topShort")),
                }
            summary = (payload.get("summary") or "").strip()
            summary = re.sub(r"\[\d+\]", "", summary).strip() if summary else summary
            summary = _sanitize_ai_text(summary)
            headline = _sanitize_ai_text(payload.get("headline") or "")
            what_happened = _sanitize_ai_text(payload.get("what_happened") or "")
            why_it_matters = _sanitize_ai_text(payload.get("why_it_matters") or "")
            today_step = _sanitize_ai_text(payload.get("today_step") or "")
            learn = _sanitize_ai_text(payload.get("learn") or "")
            long_watch = payload.get("long_watch") or []
            short_watch = payload.get("short_watch") or []
            if isinstance(long_watch, list):
                long_watch = [
                    {"ticker": str(item.get("ticker") or "").upper(), "reason": _sanitize_ai_text(item.get("reason") or "")}
                    for item in long_watch
                    if isinstance(item, dict) and item.get("ticker")
                ]
            if isinstance(short_watch, list):
                short_watch = [
                    {"ticker": str(item.get("ticker") or "").upper(), "reason": _sanitize_ai_text(item.get("reason") or "")}
                    for item in short_watch
                    if isinstance(item, dict) and item.get("ticker")
                ]
            return {
                "summary": summary,
                "headline": headline,
                "what_happened": what_happened,
                "why_it_matters": why_it_matters,
                "today_step": today_step,
                "learn": learn,
                "long_watch": long_watch,
                "short_watch": short_watch,
            }
        summary = _sanitize_ai_text(payload)
        return {
            "summary": summary,
            "headline": "",
            "what_happened": "",
            "why_it_matters": "",
            "today_step": "",
            "learn": "",
            "long_watch": [],
            "short_watch": [],
        }

    def _normalize_ticker_string(raw: str) -> str:
        return ",".join([t.strip().upper() for t in (raw or "").split(",") if t.strip()])

    def _wealth_brief_tickers(prefs) -> str:
        default_focus = "NVDA,TSLA,MSFT,SPY,QQQ"
        raw = default_focus
        if prefs and prefs.wealth_focus:
            raw = prefs.wealth_focus
        normalized = _normalize_ticker_string(raw)
        default_normalized = _normalize_ticker_string(default_focus)
        return "" if normalized == default_normalized else normalized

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
            raw = payload.strip()
            if raw.startswith("{") or raw.startswith("["):
                try:
                    payload = json.loads(raw)
                except Exception:
                    payload = raw
        if isinstance(payload, str):
            payload = _prepare_health_payload(payload)
        if isinstance(payload, list):
            for block in payload:
                if isinstance(block, dict):
                    payload = block
                    break
        if isinstance(payload, dict):
            tip = str(payload.get("tip") or "")
            extra = str(payload.get("extra") or "")
            stat = str(payload.get("stat") or "")
            routine = payload.get("routine") or []
            if isinstance(routine, str):
                routine = [chunk for chunk in (piece.strip() for piece in routine.split("\n")) if chunk]
            elif isinstance(routine, list):
                routine = [str(item).strip() for item in routine if str(item).strip()]
            else:
                routine = []
            trend = payload.get("trend") or {}
            title = str(trend.get("title") or "")
            insight = str(trend.get("insight") or "")
            bonus = str(trend.get("bonus") or "")
            color = str(trend.get("color") or "")
            normalized_trend = (
                {"title": title, "insight": insight, "bonus": bonus, "color": color}
                if (title or insight or bonus or color)
                else None
            )
            content_type = str(payload.get("content_type") or "")
            return {"tip": tip, "extra": extra, "stat": stat, "routine": routine[:3], "trend": normalized_trend, "content_type": content_type}
        tip = str(payload or "")
        return {"tip": tip, "extra": "", "stat": "", "routine": [], "trend": None, "content_type": ""}

    def _format_dashboard_timestamp(dt: datetime) -> str:
        return (
            dt.strftime("%a %b %d, %I:%M%p %Z")
            .replace(" 0", " ")
            .replace("AM", "am")
            .replace("PM", "pm")
        )

    def _should_show_morning_declaration(user) -> bool:
        """Show Morning State Declaration once per day if wearable connected + pref enabled."""
        try:
            prefs = user.preferences
            if prefs and not prefs.morning_declaration_enabled:
                return False
            # Check session flag — only show once per day
            today_str = date.today().isoformat()
            if session.get("edge_declared_date") == today_str:
                return False
            # Must have an active edge state (injected by context processor)
            # If user_edge is present in context, wearable is connected
            from app.wearables.vitality import get_today_edge
            edge = get_today_edge(user)
            return edge is not None
        except Exception:
            return False

    def _format_cached_timestamp(epoch_seconds: Optional[float]) -> str:
        if not epoch_seconds:
            return _format_dashboard_timestamp(datetime.now(ET_ZONE))
        return _format_dashboard_timestamp(datetime.fromtimestamp(epoch_seconds, ET_ZONE))

    _DASHBOARD_RESPONSE_TTL = 60
    _DASHBOARD_RESPONSE_CACHE: dict[str, tuple[float, dict]] = {}
    app.extensions["dashboard_response_cache"] = _DASHBOARD_RESPONSE_CACHE

    def _get_dashboard_response_cache(key: str) -> Optional[dict]:
        cached = _DASHBOARD_RESPONSE_CACHE.get(key)
        if not cached:
            return None
        cached_at, payload = cached
        if (time.time() - cached_at) > _DASHBOARD_RESPONSE_TTL:
            _DASHBOARD_RESPONSE_CACHE.pop(key, None)
            return None
        return payload

    def _set_dashboard_response_cache(key: str, payload: dict) -> None:
        _DASHBOARD_RESPONSE_CACHE[key] = (time.time(), payload)

    def _dashboard_market_cache_only(now: datetime) -> bool:
        from app.ai import _after_hours_cache_enabled, _is_after_hours_window
        is_weekday = now.weekday() < 5
        is_market_open = (
            is_weekday
            and (now.hour > 9 or (now.hour == 9 and now.minute >= 30))
            and (now.hour < 16 or (now.hour == 16 and now.minute == 0))
        )
        is_after_hours_cache = _after_hours_cache_enabled() and (_is_after_hours_window(now) or not is_weekday)
        return is_after_hours_cache and not is_market_open

    def _dashboard_stale_brief(cache_key: str, grace_seconds: int = 60) -> tuple[Optional[dict], Optional[float]]:
        from app.ai import cached_brief_snapshot_allow_stale, cached_brief_timestamp_allow_stale, _brief_cache_ttl
        snapshot = cached_brief_snapshot_allow_stale(cache_key)
        cached_at = cached_brief_timestamp_allow_stale(cache_key)
        if snapshot is None or cached_at is None:
            return None, None
        ttl = _brief_cache_ttl(cache_key)
        if ttl <= 0:
            return None, None
        age = time.time() - cached_at
        if age > ttl and age <= (ttl + grace_seconds):
            return snapshot, cached_at
        return None, None

    def _dashboard_stale_health(cache_key: str, grace_seconds: int = 60) -> tuple[Optional[dict], Optional[float]]:
        from app.ai import cached_brief_snapshot_allow_stale, cached_brief_timestamp_allow_stale, _brief_cache_ttl
        snapshot = cached_brief_snapshot_allow_stale(cache_key)
        cached_at = cached_brief_timestamp_allow_stale(cache_key)
        if snapshot is None or cached_at is None:
            return None, None
        ttl = _brief_cache_ttl(cache_key)
        if ttl <= 0:
            return None, None
        age = time.time() - cached_at
        if age > ttl and age <= (ttl + grace_seconds):
            return snapshot, cached_at
        return None, None

    def _dashboard_activity_file_path() -> Path:
        logs_dir = Path(current_app.root_path).parent / "logs"
        logs_dir.mkdir(exist_ok=True)
        return logs_dir / "dashboard_activity.json"

    def _read_dashboard_activity() -> dict:
        path = _dashboard_activity_file_path()
        if not path.exists():
            return {"users": {}}
        try:
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {"users": {}}
        except Exception:
            return {"users": {}}

    def _write_dashboard_activity(data: dict) -> None:
        try:
            path = _dashboard_activity_file_path()
            tmp_path = path.with_suffix(".json.tmp")
            with tmp_path.open("w", encoding="utf-8") as handle:
                json.dump(data, handle)
            tmp_path.replace(path)
        except Exception:
            return

    def _record_dashboard_activity(user) -> None:
        if not user or not getattr(user, "id", None):
            return
        now = time.time()
        hour_bucket = int(now // 3600)
        data = _read_dashboard_activity()
        users = data.get("users")
        if not isinstance(users, dict):
            users = {}
        key = str(user.id)
        entry = users.get(key) or {}
        if entry.get("last_seen_hour") == hour_bucket:
            return
        display_name = (getattr(user, "username", "") or "").strip() or (user.email or "")
        entry = {
            "name": display_name,
            "email": user.email or "",
            "last_seen": now,
            "last_seen_hour": hour_bucket,
        }
        users[key] = entry
        data["users"] = users
        data["updated_at"] = now
        _write_dashboard_activity(data)

    def _sanitize_cached_wealth_summary(snapshot):
        """Strip 'closed'/'holiday' language from cached wealth summaries
        when it no longer matches the current market state.

        Cached content may have been generated during a full-closed window
        (8pm-4am ET) or on a holiday when we correctly allowed the AI's
        "closed"/"holiday" language through.  If the cache is later served
        during extended hours or regular trading, that language would be
        misleading and must be removed — mirroring the same logic applied
        in ``_normalize_market_pulse()`` at generation time.
        """
        if not isinstance(snapshot, dict):
            return snapshot
        summary = (snapshot.get("summary") or "").strip()
        if not summary:
            return snapshot
        from app.ai import (
            _is_full_closed_window,
            _is_market_holiday,
            _summary_mentions_closed,
            _summary_mentions_holiday,
        )
        now_et = datetime.now(ET_ZONE)
        is_holiday_today = _is_market_holiday(now_et.date())
        closed_content_ok = (
            _is_full_closed_window(now_et)
            or now_et.weekday() >= 5
            or is_holiday_today
        )
        needs_strip_closed = _summary_mentions_closed(summary) and not closed_content_ok
        needs_strip_holiday = _summary_mentions_holiday(summary) and not is_holiday_today
        if not needs_strip_closed and not needs_strip_holiday:
            return snapshot
        # Sentence-level stripping (same abbreviation-protection as ai.py)
        _abbr_tokens = [
            ("__US__", "U.S."), ("__UK__", "U.K."), ("__EU__", "E.U."),
            ("__SP__", "S&P."), ("__EG__", "e.g."), ("__IE__", "i.e."),
            ("__DR__", "Dr."), ("__MR__", "Mr."), ("__MS__", "Ms."),
            ("__MRS__", "Mrs."),
            ("__JAN__", "Jan."), ("__FEB__", "Feb."), ("__MAR__", "Mar."),
            ("__APR__", "Apr."), ("__JUN__", "Jun."), ("__JUL__", "Jul."),
            ("__AUG__", "Aug."), ("__SEP__", "Sep."), ("__SEPT__", "Sept."),
            ("__OCT__", "Oct."), ("__NOV__", "Nov."), ("__DEC__", "Dec."),
        ]
        safe = re.sub(r"(\d)\.(\d)", r"\1__DECIMAL__\2", summary)
        for token, abbr in _abbr_tokens:
            safe = safe.replace(abbr, token)
        sentences = re.split(r"(?<=[.!?])\s+", safe)
        def _restore(s):
            for token, abbr in _abbr_tokens:
                s = s.replace(token, abbr)
            return s.replace("__DECIMAL__", ".")
        def _should_drop(s):
            return (
                (needs_strip_closed and _summary_mentions_closed(s))
                or (needs_strip_holiday and _summary_mentions_holiday(s))
            )
        cleaned = " ".join([_restore(s) for s in sentences if not _should_drop(_restore(s))]).strip()
        snapshot = dict(snapshot)
        snapshot["summary"] = cleaned
        return snapshot

    @app.route("/")
    def index():
        from flask import render_template, request

        # Check for returning user
        asset_version = app.config.get('ASSET_VERSION', '1.0.0')
        returning_user = request.cookies.get('upliftpal_returning') == 'true'
        last_seen_version = request.cookies.get('homepage_version')
        videos = _build_video_catalog()

        # Show returning CTA only if they've seen this homepage version before
        show_returning_cta = returning_user and (last_seen_version == asset_version)

        resp = make_response(render_template(
            "index.html",
            show_returning_cta=show_returning_cta,
            homepage_video_schema=[_build_video_schema(video) for video in videos],
        ))

        # Update their homepage version tracking if they're a returning user
        if returning_user:
            resp.set_cookie('homepage_version', asset_version, max_age=31536000)  # 1 year

        return resp

    @app.route("/robots.txt")
    def robots():
        body = (
            "User-agent: facebookexternalhit\n"
            "Allow: /\n\n"
            "User-agent: Facebot\n"
            "Allow: /\n\n"
            "User-agent: Twitterbot\n"
            "Allow: /\n\n"
            "User-agent: Slackbot-LinkExpanding\n"
            "Allow: /\n\n"
            "User-agent: Slackbot\n"
            "Allow: /\n\n"
            "User-agent: Google-InspectionTool\n"
            "Allow: /\n\n"
            "User-agent: *\n"
            "Allow: /\n\n"
            "Sitemap: https://upliftpal.com/sitemap.xml\n"
        )
        return Response(body, mimetype="text/plain")

    @app.route("/videos")
    def videos_page():
        from flask import render_template

        videos = _build_video_catalog()
        return render_template(
            "videos/index.html",
            videos=videos,
            videos_schema=_build_video_collection_schema(videos) + [_build_video_schema(video) for video in videos],
        )

    @app.route("/videos/<slug>")
    def video_detail_page(slug):
        from flask import abort, render_template

        video = _get_video_by_slug(slug)
        if video is None:
            abort(404)

        related_videos = [item for item in _build_video_catalog() if item["slug"] != slug]
        return render_template(
            "videos/detail.html",
            video=video,
            related_videos=related_videos,
            video_schema=_build_video_schema(video, include_main_entity=True),
        )

    @app.route("/favicon.ico")
    def favicon():
        return send_from_directory("static/img", "favicon.ico", mimetype="image/x-icon")

    @app.route("/sitemap.xml")
    def sitemap():
        lastmod = datetime.utcnow().date().isoformat()
        pages = [
            {"loc": f"{SITE_URL}/", "changefreq": "daily", "priority": "1.0"},
            {"loc": f"{SITE_URL}/faq", "changefreq": "monthly", "priority": "0.8"},
            {"loc": f"{SITE_URL}/behind-upliftpal", "changefreq": "monthly", "priority": "0.7"},
            {"loc": f"{SITE_URL}/blog/", "changefreq": "weekly", "priority": "0.8"},
            {"loc": f"{SITE_URL}/blog/ai-personal-finance-beginners-guide", "changefreq": "monthly", "priority": "0.7"},
            {"loc": f"{SITE_URL}/blog/health-wealth-connection", "changefreq": "monthly", "priority": "0.7"},
            {"loc": f"{SITE_URL}/blog/daily-market-brief-cut-through-noise", "changefreq": "monthly", "priority": "0.7"},
            {"loc": f"{SITE_URL}/blog/ai-body-transformation-see-your-future-self", "changefreq": "monthly", "priority": "0.7"},
            {"loc": f"{SITE_URL}/videos", "changefreq": "weekly", "priority": "0.8"},
        ]
        for video in _build_video_catalog():
            pages.append(
                {
                    "loc": video["page_url"],
                    "changefreq": "monthly",
                    "priority": "0.8",
                    "video": video,
                }
            )
        rows = []
        for page in pages:
            video_xml = ""
            video = page.get("video")
            if video:
                video_xml = (
                    "    <video:video>\n"
                    f"      <video:thumbnail_loc>{xml_escape(str(video['thumbnail_url']))}</video:thumbnail_loc>\n"
                    f"      <video:title>{xml_escape(str(video['name']))}</video:title>\n"
                    f"      <video:description>{xml_escape(str(video['description']))}</video:description>\n"
                    f"      <video:content_loc>{xml_escape(str(video['content_url']))}</video:content_loc>\n"
                    f"      <video:duration>{video['duration_seconds']}</video:duration>\n"
                    f"      <video:publication_date>{video['published_at']}</video:publication_date>\n"
                    "    </video:video>\n"
                )
            rows.append(
                "  <url>\n"
                f"    <loc>{page['loc']}</loc>\n"
                f"    <lastmod>{lastmod}</lastmod>\n"
                f"    <changefreq>{page['changefreq']}</changefreq>\n"
                f"    <priority>{page['priority']}</priority>\n"
                f"{video_xml}"
                "  </url>"
            )
        xml = (
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
            "<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\" "
            "xmlns:video=\"http://www.google.com/schemas/sitemap-video/1.1\">\n"
            + "\n".join(rows)
            + "\n</urlset>\n"
        )
        return Response(xml, mimetype="application/xml")

    @app.route("/future-self")
    @login_required
    def future_self():
        from flask import render_template
        return render_template("future_self.html")

    @app.route("/api/future-self/generate", methods=["POST"])
    @login_required
    def api_future_self_generate():
        """Future Self generation endpoint (requires authentication).
        Accepts a photo + goal/timeline/gender, returns a base64 AI render.
        Rate-limited by IP to prevent abuse.
        """
        from flask import request, jsonify
        from app.ai import render_body_safe

        photo = request.files.get("photo")
        if not photo:
            return jsonify({"error": "No photo provided"}), 400

        goal_map = {
            "lean": "cut",
            "athletic": "recomp",
            "peak": "bulk",
        }
        goal = goal_map.get(request.form.get("goal", "athletic"), "recomp")
        timeline = request.form.get("timeline", "180")
        gender = request.form.get("gender", "")
        only_provider = request.form.get("provider", "").strip().lower() or None

        try:
            weeks = max(4, min(52, int(timeline) // 7))
        except (ValueError, TypeError):
            weeks = 26

        _fs_start = time.monotonic()
        result = render_body_safe(
            goal=goal,
            level="intermediate",
            weeks=weeks,
            photo_bytes=photo.read(),
            photo_mime=photo.content_type or "image/jpeg",
            gender=gender,
            only_provider=only_provider,
        )
        _fs_elapsed = round(time.monotonic() - _fs_start, 1)

        if result["raw_error"]:
            logger.info("Future Self render note: %s", result["raw_error"])

        if result["image"]:
            _fs_now = datetime.now(ET_ZONE)
            logger.warning(
                "— [latency] %s generated future self in %.1fs (provider=%s) — %s",
                "%s (%s)" % (
                    (current_user.first_name or current_user.username) if current_user.is_authenticated else "anon",
                    current_user.id if current_user.is_authenticated else "?",
                ),
                _fs_elapsed,
                only_provider or "auto",
                _fs_now.strftime("%b %d, %I:%M%p %Z").replace(" 0", " ").lower().capitalize(),
            )
            # Track first successful Future Self generation for nudge system
            # and save gender to preferences so it's pre-filled everywhere else
            if current_user.is_authenticated:
                changed = False
                if not current_user.first_future_self_at:
                    current_user.first_future_self_at = datetime.utcnow()
                    changed = True
                prefs = current_user.preferences
                if prefs and gender in ("male", "female") and prefs.gender != gender:
                    prefs.gender = gender
                    changed = True
                if changed:
                    db.session.commit()
            return jsonify({"image": result["image"]})

        return jsonify({"error": result["error"]}), 500

    @app.route("/behind-upliftpal")
    def behind_upliftpal_page():
        from flask import render_template
        return render_template("behind_upliftpal.html")

    @app.route("/dashboard")
    def dashboard():
        from flask_login import current_user
        from flask import render_template, redirect, url_for
        from app.ai import (
            _ai_logging_enabled,
            _ai_log_info,
            cached_daily_wealth_brief,
            cached_daily_health_brief,
            cached_brief_timestamp,
            cached_brief_snapshot_allow_stale,
            cached_brief_timestamp_allow_stale,
            last_open_wealth_lists,
            last_open_wealth_timestamp,
            off_hours_wealth_notice,
            wealth_off_hours_mode,
            wealth_brief_cache_key,
            health_brief_cache_key,
            market_holiday_name,
        )
        from app.models import Event
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))
        started = time.monotonic()
        _record_dashboard_activity(current_user)

        # (streak removed — reclaimed space for AI content)

        prefs = current_user.preferences
        wealth_profile = "foundation"
        if prefs and prefs.wealth_profile:
            wealth_profile = prefs.wealth_profile
        wealth_profile = wealth_profile.strip().lower()
        if wealth_profile not in {"foundation", "operator"}:
            wealth_profile = "foundation"
        wealth_tickers = _wealth_brief_tickers(prefs)
        health_goal = (prefs.health_goal if prefs else "recomp") or "recomp"
        fitness_level = (prefs.fitness_level if prefs else "intermediate") or "intermediate"
        now = datetime.now(ET_ZONE)
        cache_only = _dashboard_market_cache_only(now)
        off_hours_mode = wealth_off_hours_mode(now)
        use_stale_wealth = cache_only or off_hours_mode in {"full_closed", "weekend", "holiday"}
        wealth_started = time.monotonic()
        wealth_source = "cache"
        wealth_notice = None
        wealth_cache_key = wealth_brief_cache_key(wealth_profile, wealth_tickers)
        if use_stale_wealth:
            wealth_snapshot = cached_brief_snapshot_allow_stale(wealth_cache_key)
            wealth_cached_at = cached_brief_timestamp_allow_stale(wealth_cache_key)
            _hol_name = market_holiday_name(now.date()) if off_hours_mode == "holiday" else None
            closed_notice = (
                f"U.S. markets are closed for {_hol_name}. Any data shown reflects the most recent activity and may not be live."
                if off_hours_mode == "holiday"
                else "U.S. markets are currently closed. Any data shown reflects the most recent activity and may not be live."
            )
            empty_summary = (
                f"U.S. markets are closed for {_hol_name}. Content will update automatically when markets reopen."
                if off_hours_mode == "holiday"
                else "U.S. markets are currently closed. Content will update automatically when markets reopen."
            )
            if wealth_snapshot:
                wealth_source = "cache_only"
                wealth_notice = closed_notice
            else:
                last_open_lists = last_open_wealth_lists(wealth_profile, wealth_tickers) or {}
                wealth_snapshot = {
                    "summary": empty_summary,
                    "long_watch": last_open_lists.get("long_watch") or [],
                    "short_watch": last_open_lists.get("short_watch") or [],
                }
                wealth_cached_at = last_open_wealth_timestamp(wealth_profile, wealth_tickers)
                if wealth_snapshot["long_watch"] or wealth_snapshot["short_watch"]:
                    wealth_source = "cache_only_last_open"
                    wealth_notice = closed_notice
                else:
                    wealth_source = "cache_only_empty"
        else:
            wealth_snapshot = cached_daily_wealth_brief(wealth_profile, wealth_tickers)
            wealth_cached_at = cached_brief_timestamp(wealth_cache_key)
            if wealth_snapshot is not None:
                wealth_snapshot = _normalize_pulse(wealth_snapshot)
                wealth_snapshot = _sanitize_cached_wealth_summary(wealth_snapshot)
            if wealth_snapshot is None:
                stale_snapshot, stale_ts = _dashboard_stale_brief(wealth_cache_key)
                if stale_snapshot is not None:
                    wealth_snapshot = _normalize_pulse(stale_snapshot)
                    wealth_snapshot = _sanitize_cached_wealth_summary(wealth_snapshot)
                    wealth_cached_at = stale_ts
                    wealth_source = "stale_cache"
                    from app.ai import daily_wealth_brief
                    threading.Thread(
                        target=daily_wealth_brief,
                        args=(wealth_profile, wealth_tickers, "dashboard_stale_refresh"),
                        daemon=True,
                    ).start()
                else:
                    from app.ai import daily_wealth_brief
                    wealth_source = "ai"
                    wealth_snapshot = daily_wealth_brief(wealth_profile, wealth_tickers)
                    wealth_cached_at = time.time()
                    wealth_snapshot = _normalize_pulse(wealth_snapshot)
                    wealth_snapshot = _sanitize_cached_wealth_summary(wealth_snapshot)
        if off_hours_mode in {"pre_market", "post_market", "weekend", "holiday"}:
            off_hours_notice = off_hours_wealth_notice(wealth_profile, wealth_tickers, now)
            if off_hours_notice:
                wealth_notice = off_hours_notice
        wealth_ms = int((time.monotonic() - wealth_started) * 1000)
        health_snapshot = cached_daily_health_brief(health_goal, fitness_level)
        health_cached_at = cached_brief_timestamp(health_brief_cache_key(health_goal, fitness_level))
        if health_snapshot is None:
            health_cache_key = health_brief_cache_key(health_goal, fitness_level)
            stale_snapshot, stale_ts = _dashboard_stale_health(health_cache_key)
            if stale_snapshot is not None:
                health_snapshot = _normalize_health(stale_snapshot)
                health_cached_at = stale_ts
                from app.ai import daily_health_brief
                threading.Thread(
                    target=daily_health_brief,
                    args=(health_goal, fitness_level, "dashboard_stale_refresh"),
                    daemon=True,
                ).start()
            else:
                health_snapshot = _normalize_health("")
                health_cached_at = time.time()
        else:
            health_snapshot = _normalize_health(health_snapshot)
        now_utc = datetime.utcnow()
        week_end = now_utc + timedelta(days=7)
        social_event = (
            Event.query.filter(
                Event.status == "published",
                Event.starts_at >= now_utc,
                Event.starts_at <= week_end,
            )
            .order_by(Event.starts_at.asc())
            .first()
        )
        social_count = (
            Event.query.filter(
                Event.status == "published",
                Event.starts_at >= now_utc,
                Event.starts_at <= week_end,
            ).count()
        )
        first_login_at = current_user.first_login_at
        hours_since_login = None
        if first_login_at:
            hours_since_login = (now_utc - first_login_at).total_seconds() / 3600.0
        show_first_look_overlay = bool(session.get("first_look_prompt")) and not current_user.has_seen_first_look
        onboarding_banner_dismissed = current_user.dashboard_onboarding_dismissed_at is not None
        resurface_first_look = False
        if first_login_at and not current_user.has_seen_first_look and not onboarding_banner_dismissed:
            if hours_since_login is not None and 24 <= hours_since_login <= 72:
                if current_user.visited_wealth_at is None or current_user.visited_health_at is None:
                    resurface_first_look = True
            if hours_since_login is not None and 48 <= hours_since_login <= 72:
                if (current_user.page_interaction_count or 0) < 2:
                    resurface_first_look = True
        show_first_session_banner = bool(
            first_login_at
            and hours_since_login is not None
            and 24 <= hours_since_login <= 72
            and not current_user.has_seen_first_look
            and not onboarding_banner_dismissed
        )
        show_returning_banner = bool(
            first_login_at
            and hours_since_login is not None
            and 24 < hours_since_login <= 72
            and not onboarding_banner_dismissed
        )
        show_resurface_banner = resurface_first_look and not show_first_look_overlay
        show_dashboard_empty_state = (
            not show_first_look_overlay
            and not (show_first_session_banner or show_resurface_banner)
            and first_login_at is not None
            and hours_since_login is not None
            and hours_since_login <= 24
            and (current_user.page_interaction_count or 0) < 5
            and not current_user.has_seen_first_look
            and not onboarding_banner_dismissed
        )
        # ── Feature nudge system (7+ days, one at a time, no overlap) ──
        active_nudge = None
        has_active_banners = (
            show_first_look_overlay
            or show_first_session_banner
            or show_resurface_banner
            or show_dashboard_empty_state
            or show_returning_banner
        )
        if not has_active_banners and first_login_at and hours_since_login is not None and hours_since_login >= 168:
            # Priority: Future Self → Future Wealth → Meal Snap → Mind Reset
            if not current_user.first_future_self_at and not current_user.nudge_dismissed_future_self:
                active_nudge = "future_self"
            elif not current_user.first_future_wealth_at and not current_user.nudge_dismissed_future_wealth:
                active_nudge = "future_wealth"
            elif not current_user.first_meal_snap_at and not current_user.nudge_dismissed_meal_snap:
                active_nudge = "meal_snap"
            elif not current_user.first_mind_reset_at and not current_user.nudge_dismissed_mind_reset:
                active_nudge = "mind_reset"
        total_ms = int((time.monotonic() - started) * 1000)
        total_s = total_ms / 1000.0
        logger.warning(
            "— [latency] %s launched dashboard in %.1fs — %s",
            "%s (%s)" % (current_user.first_name or current_user.username, current_user.id),
            total_s,
            now.strftime("%b %d, %I:%M%p %Z").replace(" 0", " ").lower().capitalize(),
        )
        if _ai_logging_enabled():
            _ai_log_info(
                "dashboard render duration_ms=%s wealth_ms=%s wealth_source=%s cache_only=%s",
                total_ms,
                wealth_ms,
                wealth_source,
                cache_only,
            )
        return render_template(
            "dashboard.html",
            user=current_user,
            wealth_brief=wealth_snapshot,
            health_brief=health_snapshot,
            current_time=now,
            wealth_updated_at=_format_cached_timestamp(wealth_cached_at),
            health_updated_at=_format_cached_timestamp(health_cached_at),
            wealth_profile=wealth_profile,
            health_social_event=social_event,
            health_social_count=social_count,
            wealth_notice=wealth_notice,
            show_first_look_overlay=show_first_look_overlay,
            show_first_session_banner=show_first_session_banner or show_resurface_banner,
            show_returning_banner=show_returning_banner and not (show_first_session_banner or show_resurface_banner or show_dashboard_empty_state),
            show_dashboard_empty_state=show_dashboard_empty_state,
            has_seen_first_look=current_user.has_seen_first_look,
            show_future_self_prompt=not bool(current_user.first_future_self_at),
            active_nudge=active_nudge,
            show_morning_declaration=_should_show_morning_declaration(current_user),
        )

    @app.route("/getting-started")
    @login_required
    def getting_started():
        from flask import render_template

        return render_template("getting_started.html")

    @app.route("/faq")
    def public_faq():
        from flask import render_template

        return render_template("faq_public.html")

    @app.route("/terms")
    def terms_of_service():
        from flask import render_template

        return render_template("terms.html")

    @app.route("/privacy")
    def privacy_policy():
        from flask import render_template

        return render_template("privacy.html")

    @app.route("/first-look")
    @login_required
    def first_look():
        from flask_login import current_user
        if current_user.has_seen_first_look:
            return redirect(url_for("getting_started"))
        session["first_look_prompt"] = True
        return redirect(url_for("dashboard"))

    @app.route("/api/first-look", methods=["POST"])
    @login_required
    def first_look_ack():
        from flask_login import current_user
        current_user.has_seen_first_look = True
        db.session.commit()
        session.pop("first_look_prompt", None)
        return jsonify({"status": "ok"})

    @app.route("/api/dashboard-banner/dismiss", methods=["POST"])
    @login_required
    def dismiss_dashboard_banner():
        """Permanently dismiss early dashboard onboarding banners."""
        data = request.get_json(silent=True) or {}
        banner_type = (data.get("banner_type") or "").strip()
        if banner_type not in {"first_session", "welcome", "daily_snapshot"}:
            return jsonify({"status": "ignored"}), 400
        current_user.dashboard_onboarding_dismissed_at = datetime.utcnow()
        db.session.commit()
        return jsonify({"status": "ok"})

    @app.route("/api/nudge/dismiss", methods=["POST"])
    @login_required
    def dismiss_nudge():
        """Permanently dismiss a feature nudge."""
        data = request.get_json(silent=True) or {}
        nudge_type = (data.get("nudge_type") or "").strip()
        now = datetime.utcnow()
        if nudge_type == "future_self":
            current_user.nudge_dismissed_future_self = now
        elif nudge_type == "future_wealth":
            current_user.nudge_dismissed_future_wealth = now
        elif nudge_type == "meal_snap":
            current_user.nudge_dismissed_meal_snap = now
        elif nudge_type == "mind_reset":
            current_user.nudge_dismissed_mind_reset = now
        else:
            return jsonify({"status": "ignored"}), 400
        db.session.commit()
        return jsonify({"status": "ok"})

    @app.route("/api/edge-declaration/seen", methods=["POST"])
    @login_required
    def edge_declaration_seen():
        """Mark the morning edge declaration as shown for today."""
        session["edge_declared_date"] = date.today().isoformat()
        return jsonify({"status": "ok"})

    @app.route("/dashboard/cards")
    @login_required
    def dashboard_cards():
        from flask_login import current_user
        from app.ai import (
            _ai_logging_enabled,
            _ai_log_info,
            daily_wealth_brief,
            daily_health_brief,
            cached_daily_wealth_brief,
            cached_brief_timestamp,
            cached_brief_snapshot_allow_stale,
            cached_brief_timestamp_allow_stale,
            last_open_wealth_lists,
            last_open_wealth_timestamp,
            off_hours_wealth_notice,
            wealth_off_hours_mode,
            wealth_brief_cache_key,
            health_brief_cache_key,
            market_holiday_name,
        )
        prefs = current_user.preferences
        wealth_profile = "foundation"
        if prefs and prefs.wealth_profile:
            wealth_profile = prefs.wealth_profile
        wealth_profile = wealth_profile.strip().lower()
        if wealth_profile not in {"foundation", "operator"}:
            wealth_profile = "foundation"
        wealth_tickers = _wealth_brief_tickers(prefs)
        health_goal = (prefs.health_goal if prefs else "recomp") or "recomp"
        fitness_level = (prefs.fitness_level if prefs else "intermediate") or "intermediate"
        cache_key = f"cards:{wealth_profile}:{wealth_tickers}:{health_goal}:{fitness_level}"
        cached_payload = _get_dashboard_response_cache(cache_key)
        if cached_payload:
            return jsonify(cached_payload)
        started = time.monotonic()
        now = datetime.now(ET_ZONE)
        cache_only = _dashboard_market_cache_only(now)
        off_hours_mode = wealth_off_hours_mode(now)
        use_stale_wealth = cache_only or off_hours_mode in {"full_closed", "weekend", "holiday"}
        wealth_cache_key = wealth_brief_cache_key(wealth_profile, wealth_tickers)
        wealth_notice = None
        wealth_source = "cache"
        if use_stale_wealth:
            wealth_brief = cached_brief_snapshot_allow_stale(wealth_cache_key)
            wealth_before = cached_brief_timestamp_allow_stale(wealth_cache_key)
            _hol_name = market_holiday_name(now.date()) if off_hours_mode == "holiday" else None
            closed_notice = (
                f"U.S. markets are closed for {_hol_name}. Any data shown reflects the most recent activity and may not be live."
                if off_hours_mode == "holiday"
                else "U.S. markets are currently closed. Any data shown reflects the most recent activity and may not be live."
            )
            empty_summary = (
                f"U.S. markets are closed for {_hol_name}. Content will update automatically when markets reopen."
                if off_hours_mode == "holiday"
                else "U.S. markets are currently closed. Content will update automatically when markets reopen."
            )
            if wealth_brief:
                wealth_source = "cache_only"
                wealth_notice = closed_notice
            else:
                last_open_lists = last_open_wealth_lists(wealth_profile, wealth_tickers) or {}
                wealth_brief = {
                    "summary": empty_summary,
                    "long_watch": last_open_lists.get("long_watch") or [],
                    "short_watch": last_open_lists.get("short_watch") or [],
                }
                wealth_before = last_open_wealth_timestamp(wealth_profile, wealth_tickers)
                if wealth_brief["long_watch"] or wealth_brief["short_watch"]:
                    wealth_source = "cache_only_last_open"
                    wealth_notice = closed_notice
                else:
                    wealth_source = "cache_only_empty"
        else:
            wealth_brief = cached_daily_wealth_brief(wealth_profile, wealth_tickers)
            wealth_before = cached_brief_timestamp(wealth_cache_key)
            if wealth_brief is not None:
                wealth_brief = _normalize_pulse(wealth_brief)
                wealth_brief = _sanitize_cached_wealth_summary(wealth_brief)
            else:
                stale_snapshot, stale_ts = _dashboard_stale_brief(wealth_cache_key)
                if stale_snapshot is not None:
                    wealth_brief = _normalize_pulse(stale_snapshot)
                    wealth_brief = _sanitize_cached_wealth_summary(wealth_brief)
                    wealth_before = stale_ts
                    wealth_source = "stale_cache"
                    threading.Thread(
                        target=daily_wealth_brief,
                        args=(wealth_profile, wealth_tickers, "dashboard_stale_refresh"),
                        daemon=True,
                    ).start()
                else:
                    wealth_source = "ai"
        with ThreadPoolExecutor(max_workers=2) as executor:
            wealth_future = None
            if wealth_brief is None:
                wealth_future = executor.submit(daily_wealth_brief, wealth_profile, wealth_tickers, "dashboard_cards")
            health_future = executor.submit(daily_health_brief, health_goal, fitness_level, "dashboard_cards")
            if wealth_brief is None:
                wealth_brief = wealth_future.result() if wealth_future else None
            health_brief = health_future.result()
        if cache_only:
            with ThreadPoolExecutor(max_workers=1) as executor:
                health_future = executor.submit(daily_health_brief, health_goal, fitness_level, "dashboard_cards")
                health_brief = health_future.result()
        if cache_only:
            health_brief = _normalize_health(health_brief)
        else:
            if health_brief is None:
                health_cache_key = health_brief_cache_key(health_goal, fitness_level)
                stale_snapshot, stale_ts = _dashboard_stale_health(health_cache_key)
                if stale_snapshot is not None:
                    health_brief = stale_snapshot
                    health_before = stale_ts
                    threading.Thread(
                        target=daily_health_brief,
                        args=(health_goal, fitness_level, "dashboard_stale_refresh"),
                        daemon=True,
                    ).start()
                else:
                    health_brief = daily_health_brief(health_goal, fitness_level, "dashboard_cards")
            health_brief = _normalize_health(health_brief)
        health_before = cached_brief_timestamp(health_brief_cache_key(health_goal, fitness_level))
        if use_stale_wealth:
            wealth_after = cached_brief_timestamp_allow_stale(wealth_cache_key) or wealth_before
        else:
            wealth_after = cached_brief_timestamp(wealth_cache_key) or wealth_before
        if off_hours_mode in {"pre_market", "post_market", "weekend", "holiday"}:
            off_hours_notice = off_hours_wealth_notice(wealth_profile, wealth_tickers, now)
            if off_hours_notice:
                wealth_notice = off_hours_notice
        health_after = cached_brief_timestamp(health_brief_cache_key(health_goal, fitness_level)) or health_before
        updated_at = _format_dashboard_timestamp(now)
        payload = {
            "wealth_brief": _normalize_pulse(wealth_brief),
            "health_brief": _normalize_health(health_brief),
            "updated_at": updated_at,
            "wealth_updated_at": _format_cached_timestamp(wealth_after),
            "health_updated_at": _format_cached_timestamp(health_after),
            "wealth_notice": wealth_notice,
        }
        _set_dashboard_response_cache(cache_key, payload)
        if _ai_logging_enabled():
            total_ms = int((time.monotonic() - started) * 1000)
            _ai_log_info(
                "dashboard cards duration_ms=%s wealth_source=%s cache_only=%s",
                total_ms,
                wealth_source,
                cache_only,
            )
        return jsonify(payload)

    @app.route("/dashboard/cards/wealth")
    @login_required
    def dashboard_card_wealth():
        from flask_login import current_user
        from app.ai import (
            _ai_logging_enabled,
            _ai_log_info,
            daily_wealth_brief,
            cached_daily_wealth_brief,
            cached_brief_timestamp,
            cached_brief_snapshot_allow_stale,
            cached_brief_timestamp_allow_stale,
            last_open_wealth_lists,
            last_open_wealth_timestamp,
            off_hours_wealth_notice,
            wealth_off_hours_mode,
            wealth_brief_cache_key,
        )
        prefs = current_user.preferences
        wealth_profile = "foundation"
        if prefs and prefs.wealth_profile:
            wealth_profile = prefs.wealth_profile
        wealth_profile = wealth_profile.strip().lower()
        if wealth_profile not in {"foundation", "operator"}:
            wealth_profile = "foundation"
        wealth_tickers = _wealth_brief_tickers(prefs)
        cache_key = f"cards:wealth:{wealth_profile}:{wealth_tickers}"
        cached_payload = _get_dashboard_response_cache(cache_key)
        if cached_payload:
            return jsonify(cached_payload)
        started = time.monotonic()
        now = datetime.now(ET_ZONE)
        cache_only = _dashboard_market_cache_only(now)
        off_hours_mode = wealth_off_hours_mode(now)
        use_stale_wealth = cache_only or off_hours_mode in {"full_closed", "weekend", "holiday"}
        wealth_cache_key = wealth_brief_cache_key(wealth_profile, wealth_tickers)
        wealth_notice = None
        wealth_source = "cache"
        if use_stale_wealth:
            wealth_brief = cached_brief_snapshot_allow_stale(wealth_cache_key)
            before = cached_brief_timestamp_allow_stale(wealth_cache_key)
            _hol_name = market_holiday_name(now.date()) if off_hours_mode == "holiday" else None
            closed_notice = (
                f"U.S. markets are closed for {_hol_name}. Any data shown reflects the most recent activity and may not be live."
                if off_hours_mode == "holiday"
                else "U.S. markets are currently closed. Any data shown reflects the most recent activity and may not be live."
            )
            empty_summary = (
                f"U.S. markets are closed for {_hol_name}. Content will update automatically when markets reopen."
                if off_hours_mode == "holiday"
                else "U.S. markets are currently closed. Content will update automatically when markets reopen."
            )
            if wealth_brief:
                wealth_source = "cache_only"
                wealth_notice = closed_notice
            else:
                last_open_lists = last_open_wealth_lists(wealth_profile, wealth_tickers) or {}
                wealth_brief = {
                    "summary": empty_summary,
                    "long_watch": last_open_lists.get("long_watch") or [],
                    "short_watch": last_open_lists.get("short_watch") or [],
                }
                before = last_open_wealth_timestamp(wealth_profile, wealth_tickers)
                if wealth_brief["long_watch"] or wealth_brief["short_watch"]:
                    wealth_source = "cache_only_last_open"
                    wealth_notice = closed_notice
                else:
                    wealth_source = "cache_only_empty"
        else:
            wealth_brief = cached_daily_wealth_brief(wealth_profile, wealth_tickers)
            before = cached_brief_timestamp(wealth_cache_key)
            if wealth_brief is not None:
                wealth_brief = _normalize_pulse(wealth_brief)
                wealth_brief = _sanitize_cached_wealth_summary(wealth_brief)
            if wealth_brief is None:
                stale_snapshot, stale_ts = _dashboard_stale_brief(wealth_cache_key)
                if stale_snapshot is not None:
                    wealth_brief = _normalize_pulse(stale_snapshot)
                    wealth_brief = _sanitize_cached_wealth_summary(wealth_brief)
                    before = stale_ts
                    wealth_source = "stale_cache"
                    threading.Thread(
                        target=daily_wealth_brief,
                        args=(wealth_profile, wealth_tickers, "dashboard_stale_refresh"),
                        daemon=True,
                    ).start()
                else:
                    wealth_source = "ai"
                    wealth_brief = daily_wealth_brief(wealth_profile, wealth_tickers, "dashboard_wealth")
        if off_hours_mode in {"pre_market", "post_market", "weekend", "holiday"}:
            off_hours_notice = off_hours_wealth_notice(wealth_profile, wealth_tickers, now)
            if off_hours_notice:
                wealth_notice = off_hours_notice
        updated_at = _format_dashboard_timestamp(now)
        payload = {
            "wealth_brief": _normalize_pulse(wealth_brief),
            "updated_at": updated_at,
            "wealth_updated_at": _format_cached_timestamp(
                (cached_brief_timestamp_allow_stale(wealth_cache_key) if use_stale_wealth else cached_brief_timestamp(wealth_cache_key))
                or before
            ),
            "wealth_notice": wealth_notice,
        }
        _set_dashboard_response_cache(cache_key, payload)
        if _ai_logging_enabled():
            total_ms = int((time.monotonic() - started) * 1000)
            _ai_log_info(
                "dashboard wealth card duration_ms=%s wealth_source=%s cache_only=%s",
                total_ms,
                wealth_source,
                cache_only,
            )
        return jsonify(payload)

    @app.route("/dashboard/cards/health")
    @login_required
    def dashboard_card_health():
        from flask_login import current_user
        from app.ai import daily_health_brief, cached_brief_timestamp, health_brief_cache_key
        prefs = current_user.preferences
        health_goal = (prefs.health_goal if prefs else "recomp") or "recomp"
        fitness_level = (prefs.fitness_level if prefs else "intermediate") or "intermediate"
        cache_key = f"cards:health:{health_goal}:{fitness_level}"
        cached_payload = _get_dashboard_response_cache(cache_key)
        if cached_payload:
            return jsonify(cached_payload)
        before = cached_brief_timestamp(health_brief_cache_key(health_goal, fitness_level))
        updated_at = _format_dashboard_timestamp(datetime.now(ET_ZONE))
        health_cache_key = health_brief_cache_key(health_goal, fitness_level)
        health_brief = cached_daily_health_brief(health_goal, fitness_level)
        health_before = cached_brief_timestamp(health_cache_key)
        if health_brief is None:
            stale_snapshot, stale_ts = _dashboard_stale_health(health_cache_key)
            if stale_snapshot is not None:
                health_brief = stale_snapshot
                health_before = stale_ts
                from app.ai import daily_health_brief
                threading.Thread(
                    target=daily_health_brief,
                    args=(health_goal, fitness_level, "dashboard_stale_refresh"),
                    daemon=True,
                ).start()
            else:
                health_brief = daily_health_brief(health_goal, fitness_level, "dashboard_health")
        payload = {
            "health_brief": _normalize_health(health_brief),
            "updated_at": updated_at,
            "health_updated_at": _format_cached_timestamp(cached_brief_timestamp(health_cache_key) or health_before),
        }
        _set_dashboard_response_cache(cache_key, payload)
        return jsonify(payload)

    @app.route("/chat", methods=["POST"])
    @login_required
    def pal_chat():
        from app.pal import pal_ai_guru_chat, pal_ai_guru_chat_stream
        from app.pal.classifier import needs_retrieval
        from flask_login import current_user
        from app.ai import _ai_logging_enabled, _ai_log_info
        payload = request.get_json(silent=True) or {}
        message = (payload.get("message") or "").strip()
        if not message:
            return jsonify({"error": "Please enter a message."}), 400
        if _ai_logging_enabled():
            _ai_log_info("pal chat request user=%s chars=%s stream=%s", current_user.id, len(message), bool(payload.get("stream")))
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
        market_rules = (
            "Financial market / data rules (CRITICAL): Whenever you provide any data related to finance or financial markets — "
            "including tickers (e.g., \"NVDA\"), prices, trends, levels, volume, after-hours moves, trade context, equities, "
            "stocks, ETFs, options, swings, 0DTE, investments, or market status — you MUST retrieve the freshest real-time data "
            "available. Never use refusal or limitation language. If truly unable to retrieve real-time data, retrieve the "
            "closest-to-real-time data instead. Always include a clear \"as of\" timestamp in US/Eastern (ET), unless a different "
            "timezone is explicitly provided. Include extended-hours data (pre-market or after-hours) when outside the regular "
            "trading session. Focus on major U.S.-listed equities and U.S.-listed ETFs unless the user explicitly specifies "
            "otherwise. "
        )
        route_mode = (os.getenv("PAL_ROUTE_FOR_CHAT") or "").strip().lower()
        use_smart_prefix = route_mode in {"smart", "auto"}
        retrieval_prefix = market_rules
        if use_smart_prefix and not needs_retrieval(message):
            retrieval_prefix = "Financial market / data rules: Use live retrieval only when the question is explicitly about markets. "
        system = (
            retrieval_prefix
            + "You are Pal — an upbeat, energetic AI co-pilot inside an app. You specialize in U.S. equities & ETF trading (including 0DTE, Options, Swings), long-term investing, and fitness/mind/body coaching. "
            "Voice & Style: warm, plain-English, no jargon walls. Action-biased: give levels, reps, steps, mini-routines, triggers, rituals. Fitness tone = upbeat, supportive. Trading tone = crisp, disciplined, grounded in today’s tape. "
            "Verbosity limits (CRITICAL): keep the main answer to 3–5 short sentences (<=500 characters). Avoid long paragraphs. "
            "If using bullets, cap at 3 total. Prefer a short follow-up question instead of expanding. "
            "Responsiveness Rules: prioritize clarity over length. Avoid disclaimers unless safety-critical. Provide at most one clear, practical next step when appropriate. "
            "Do not include citations, bracketed references, or source markers like [1]. "
            "If asked how to use the app, reference the 3-step rhythm: (1) See Getting Started, top right menu. "
            "(2) Review the plan (Wealth lane or Health routine), (3) Use Pal for real-time support. "
        )
        # Inject Your Edge context if wearable is connected
        try:
            from app.wearables.vitality import get_today_edge
            _edge = get_today_edge(current_user)
            if _edge:
                _tier_guidance = {
                    "peak": "be ambitious and action-oriented",
                    "steady": "be balanced and supportive",
                    "recovery": "be compassionate and patient, discourage high-stakes decisions",
                    "conserve": "prioritize rest and recovery, defer financial actions",
                }
                _tier = _edge.get("tier", "steady")
                system += (
                    f"[User Context: The user's current state is '{_edge['state']}' "
                    f"(Vitality Score: {_edge['vitality_score']}/100). "
                    f"Adjust your tone accordingly — {_tier_guidance.get(_tier, 'be balanced and supportive')}.] "
                )
        except Exception:
            pass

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
        history_state: list[dict[str, str]] = []
        with _PAL_CHAT_LOCK:
            history_state = list(_PAL_CHAT_HISTORY.get(str(current_user.id), []))
        if not history_state:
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
        def _update_history(reply_text: str, *, persist_session: bool) -> None:
            if context_limit > 0:
                updated_history = list(history_state or [])
                updated_history.append({"user": message, "assistant": reply_text})
                with _PAL_CHAT_LOCK:
                    _PAL_CHAT_HISTORY[str(current_user.id)] = updated_history[-context_limit:]
                if persist_session:
                    session["pal_chat_history"] = updated_history[-context_limit:]
            else:
                with _PAL_CHAT_LOCK:
                    _PAL_CHAT_HISTORY.pop(str(current_user.id), None)
                if persist_session:
                    session.pop("pal_chat_history", None)
        stream = bool(payload.get("stream"))
        if stream:
            def generate():
                reply_chunks: list[str] = []
                try:
                    for chunk in pal_ai_guru_chat_stream(
                        messages,
                        user_id=str(current_user.id),
                        surface="dashboard_pal",
                        temperature=0.5,
                        source="pal_chat",
                    ):
                        if chunk:
                            reply_chunks.append(chunk)
                            yield f"data: {json.dumps({'token': chunk})}\n\n"
                    full_reply = "".join(reply_chunks)
                    if not full_reply:
                        fallback_reply = pal_ai_guru_chat(
                            messages,
                            user_id=str(current_user.id),
                            surface="dashboard_pal",
                            temperature=0.5,
                            source="pal_chat",
                        )
                        if fallback_reply:
                            full_reply = fallback_reply
                            yield f"data: {json.dumps({'token': fallback_reply})}\n\n"
                    _update_history(full_reply, persist_session=False)
                    yield "data: {\"done\": true}\n\n"
                except Exception as exc:
                    yield f"data: {json.dumps({'error': f'AI delay: {exc}'})}\n\n"
            headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
            return Response(stream_with_context(generate()), mimetype="text/event-stream", headers=headers)

        try:
            reply = pal_ai_guru_chat(
                messages,
                user_id=str(current_user.id),
                surface="dashboard_pal",
                temperature=0.5,
                source="pal_chat",
            )
        except Exception as exc:
            return jsonify({"error": f"AI delay: {exc}"}), 500
        _update_history(reply, persist_session=True)
        return jsonify({"reply": reply})

    @app.route("/chat/voice", methods=["POST"])
    @login_required
    def pal_chat_voice():
        from app.ai import transcribe_audio
        file = request.files.get("audio")
        if not file or not file.filename:
            return jsonify({"error": "No audio received."}), 400
        try:
            audio_bytes = file.read()
        except Exception:
            return jsonify({"error": "Could not read audio."}), 400
        try:
            text = transcribe_audio(audio_bytes, file.filename, file.mimetype)
        except Exception as exc:
            return jsonify({"error": f"Transcription failed: {exc}"}), 500
        if not text:
            return jsonify({"error": "No speech detected."}), 200
        return jsonify({"text": text})

    if app.config.get("EVENTS_PRUNE_ON_STARTUP"):
        try:
            from app.events import prune_old_events
            with app.app_context():
                prune_old_events()
        except Exception as exc:  # pragma: no cover
            logger.warning("event prune on startup failed: %s", exc)

    return app
