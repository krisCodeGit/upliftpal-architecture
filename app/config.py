"""Kris - This is to load env variables or secrets (mostly in .env file) to the Flask/Gunicorn environment from _init_.py."""

import os
from datetime import timedelta

class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///upliftpal.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    STRIPE_PUBLIC_KEY = os.getenv("STRIPE_PUBLIC_KEY", "")
    STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    PREMIUM_PRICE_ID = os.getenv("PREMIUM_PRICE_ID", "")
    RECURRING_PRICE_ID = os.getenv("RECURRING_PRICE_ID", "")

    RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
    PASSWORD_RESET_SENDER = os.getenv("PASSWORD_RESET_SENDER", "")
    SUPPORT_EMAIL = os.getenv("SUPPORT", "")
    EMAIL_VERIFY_EXPIRATION_MINUTES = int(os.getenv("EMAIL_VERIFY_EXPIRATION_MINUTES", "10"))

    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    OPENAI_IMAGE_EDIT_MODEL = os.getenv("OPENAI_IMAGE_EDIT_MODEL", "")
    IMAGE_EDIT_SIZE = os.getenv("IMAGE_EDIT_SIZE", "512x512")
    IMAGE_EDIT_PROVIDER = os.getenv("IMAGE_EDIT_PROVIDER", "")
    KEYAI_IMAGE_EDIT_MODEL = os.getenv("KEYAI_IMAGE_EDIT_MODEL", "")

    CHAT_CONTEXT_MESSAGES = int((os.getenv("CHAT_CONTEXT_MESSAGES") or "0").strip() or "0")
    AUDIT_LOGGING_ENABLED = (os.getenv("AUDIT", "").strip().lower() in {"1", "true", "yes", "on"})
    AUDIT_MAX_EVENTS_PER_ACTION = int(os.getenv("AUDIT_MAX_EVENTS", "3"))
    APP_LOG_LEVEL = os.getenv("APP_LOG_LEVEL", "").strip().lower()
    AI_LOGGING_ENABLED = APP_LOG_LEVEL in {"debug", "info", "1", "true", "yes", "on"}
    UPLIFTPAL_WEALTH_PROFILE_ENABLED = True
    ADMIN_EMAILS = [
        email.strip().lower()
        for email in (os.getenv("ADMIN_EMAILS", "") or "").split(",")
        if email.strip()
    ]
    EVENTS_PRUNE_DAYS = int(os.getenv("EVENTS_PRUNE_DAYS", "60"))
    EVENTS_PRUNE_OFFICIAL_DAYS = int(os.getenv("EVENTS_PRUNE_OFFICIAL_DAYS", "180"))
    EVENTS_PRUNE_ON_STARTUP = (os.getenv("EVENTS_PRUNE_ON_STARTUP", "").strip().lower() not in {"0", "false", "no", "off"})

    MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", "10485760"))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_BYTES
    STATIC_CACHE_TIMEOUT = int(os.getenv("STATIC_CACHE_TIMEOUT", "604800"))
    SEND_FILE_MAX_AGE_DEFAULT = STATIC_CACHE_TIMEOUT
    ASSET_VERSION = os.getenv("ASSET_VERSION", "1")

    SESSION_INACTIVITY_DAYS = max(1, int(os.getenv("SESSION_INACTIVITY_DAYS", "3")))
    SESSION_HARD_TIMEOUT_DAYS = max(1, int(os.getenv("SESSION_HARD_TIMEOUT_DAYS", "7")))
    SESSION_ACTIVITY_TOUCH_SECONDS = max(60, int(os.getenv("SESSION_ACTIVITY_TOUCH_SECONDS", "300")))
    PERMANENT_SESSION_LIFETIME = timedelta(days=SESSION_INACTIVITY_DAYS)

    # Wearables / Oura integration
    OURA_CLIENT_ID = os.getenv("OURA_CLIENT_ID", "")
    OURA_CLIENT_SECRET = os.getenv("OURA_CLIENT_SECRET", "")
    OURA_REDIRECT_URI = os.getenv("OURA_REDIRECT_URI", "")
    WEARABLE_SYNC_STALE_HOURS = int(os.getenv("WEARABLE_SYNC_STALE_HOURS", "4"))
    FERNET_KEY = os.getenv("FERNET_KEY", "")
