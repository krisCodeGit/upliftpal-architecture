"""Simple settings shim pulling secrets from the environment."""

import os

class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///upliftpal.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    STRIPE_PUBLIC_KEY = os.getenv("STRIPE_PUBLIC_KEY", "")
    STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    PREMIUM_PRICE_ID = os.getenv("PREMIUM_PRICE_ID", "")

    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    OPENAI_IMAGE_EDIT_MODEL = os.getenv("OPENAI_IMAGE_EDIT_MODEL", "")
    IMAGE_EDIT_SIZE = os.getenv("IMAGE_EDIT_SIZE", "512x512")
    IMAGE_EDIT_PROVIDER = os.getenv("IMAGE_EDIT_PROVIDER", "")
    KEYAI_IMAGE_EDIT_MODEL = os.getenv("KEYAI_IMAGE_EDIT_MODEL", "")

    MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", "10485760"))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_BYTES
