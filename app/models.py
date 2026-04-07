"""Database models for users, preferences, and subscriptions."""

from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm import validates
from app import db, login_manager


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_deactivated = db.Column(db.Boolean, default=False)
    deactivated_at = db.Column(db.DateTime)
    delete_after = db.Column(db.DateTime)
    first_login_at = db.Column(db.DateTime)
    last_login_at = db.Column(db.DateTime)
    has_seen_first_look = db.Column(db.Boolean, default=False)
    page_interaction_count = db.Column(db.Integer, default=0)
    last_interaction_at = db.Column(db.DateTime)
    visited_wealth_at = db.Column(db.DateTime)
    visited_health_at = db.Column(db.DateTime)
    # Feature usage tracking (for nudge system)
    first_future_self_at = db.Column(db.DateTime)
    first_meal_snap_at = db.Column(db.DateTime)
    first_mind_reset_at = db.Column(db.DateTime)
    first_future_wealth_at = db.Column(db.DateTime)
    dashboard_onboarding_dismissed_at = db.Column(db.DateTime)
    # Nudge dismissal tracking (permanent dismiss)
    nudge_dismissed_future_self = db.Column(db.DateTime)
    nudge_dismissed_meal_snap = db.Column(db.DateTime)
    nudge_dismissed_mind_reset = db.Column(db.DateTime)
    nudge_dismissed_future_wealth = db.Column(db.DateTime)
    preferences = db.relationship("Preference", backref="user", uselist=False)
    subscription = db.relationship("Subscription", backref="user", uselist=False)
    verification_status = db.relationship("EmailVerificationStatus", backref="user", uselist=False)
    audit_events = db.relationship("AuditEvent", backref="user", lazy=True)
    events = db.relationship("Event", backref="creator", lazy=True)
    event_rsvps = db.relationship("EventRSVP", backref="member", lazy=True)
    wearable_connections = db.relationship("WearableConnection", backref="user", lazy=True)
    vitality_signals = db.relationship("VitalitySignal", backref="user", lazy=True)

    def set_password(self, password):
        # Explicitly use pbkdf2 since macOS system Python lacks hashlib.scrypt
        self.password_hash = generate_password_hash(password, method="pbkdf2:sha256")

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def first_name(self):
        username = (self.username or "").strip()
        if not username:
            return ""
        return username.split()[0]

    @property
    def email_verified(self):
        return self.verification_status is not None

    @validates("email")
    def _normalize_email(self, key, value):
        return (value or "").strip().lower()


class Preference(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    wealth_focus = db.Column(db.String(128), default="")
    swing_watchlist = db.Column(db.String(128), default="")
    long_watchlist = db.Column(db.String(128), default="")
    swing_capital = db.Column(db.Float)
    swing_risk_level = db.Column(db.String(32), default="")
    portfolio_capital = db.Column(db.Float)
    risk_appetite = db.Column(db.String(32), default="")
    wealth_profile = db.Column(db.String(32), default="foundation")
    health_goal = db.Column(db.String(128), default="recomp")
    fitness_level = db.Column(db.String(64), default="intermediate")
    current_weight = db.Column(db.Float)
    target_weight = db.Column(db.Float, default=180.0)
    weight_unit = db.Column(db.String(8), default="lb")
    projection_weeks = db.Column(db.Integer, default=12)
    gender = db.Column(db.String(32), default="")
    # Wearable preferences
    wearable_nudges_enabled = db.Column(db.Boolean, default=True)
    morning_declaration_enabled = db.Column(db.Boolean, default=True)


class WearableConnection(db.Model):
    __tablename__ = "wearable_connections"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    provider = db.Column(db.String(32), nullable=False)
    access_token = db.Column(db.Text)
    refresh_token = db.Column(db.Text)
    token_expires_at = db.Column(db.DateTime)
    connected_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_sync_at = db.Column(db.DateTime)
    is_active = db.Column(db.Boolean, default=True)
    metadata_json = db.Column(db.Text, default="{}")

    __table_args__ = (
        db.UniqueConstraint("user_id", "provider", name="uq_wearable_user_provider"),
    )


class VitalitySignal(db.Model):
    __tablename__ = "vitality_signals"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    readiness_score = db.Column(db.Integer)
    sleep_score = db.Column(db.Integer)
    activity_score = db.Column(db.Integer)
    hrv_balance = db.Column(db.Integer)
    resting_hr = db.Column(db.Float)
    stress_pct = db.Column(db.Float)
    vitality_score = db.Column(db.Integer, nullable=False)
    vitality_tier = db.Column(db.String(16), nullable=False)
    edge_state = db.Column(db.String(32), nullable=False)
    source_provider = db.Column(db.String(32), default="oura")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("user_id", "date", name="uq_vitality_user_date"),
        db.Index("idx_vitality_user_date", "user_id", "date"),
    )


class AdminSetting(db.Model):
    __tablename__ = "admin_setting"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text, default="")
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Subscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), unique=True)
    is_premium = db.Column(db.Boolean, default=False)
    stripe_customer_id = db.Column(db.String(128))
    stripe_sub_id = db.Column(db.String(128))
    current_period_end = db.Column(db.DateTime)

    def is_active(self, now=None):
        if not self.is_premium:
            return False
        if self.current_period_end is None:
            return True
        now = now or datetime.utcnow()
        return self.current_period_end > now


class EmailVerificationStatus(db.Model):
    __tablename__ = "email_verification_status"

    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    verified_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class EmailVerificationChallenge(db.Model):
    __tablename__ = "email_verification_challenge"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    token = db.Column(db.String(128), unique=True, nullable=False)
    code_hash = db.Column(db.String(256), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    consumed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User", backref="pending_verifications")


class AuditEvent(db.Model):
    __tablename__ = "audit_events"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    action = db.Column(db.String(64), nullable=False)
    details = db.Column(db.JSON, default=dict)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Event(db.Model):
    __tablename__ = "events"

    id = db.Column(db.Integer, primary_key=True)
    creator_user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    is_official = db.Column(db.Boolean, default=False)
    status = db.Column(db.String(16), default="pending")
    title = db.Column(db.String(200), nullable=False)
    starts_at = db.Column(db.DateTime, nullable=False)
    ends_at = db.Column(db.DateTime)
    type = db.Column(db.String(16), default="in_person")
    city = db.Column(db.String(120), default="")
    venue = db.Column(db.String(200), default="")
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    category = db.Column(db.String(24), default="other")
    level = db.Column(db.String(24), default="any")
    capacity = db.Column(db.Integer)
    description = db.Column(db.Text)
    external_url = db.Column(db.String(400))
    cover_image_url = db.Column(db.String(400))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.Index("idx_events_starts_at", "starts_at"),
        db.Index("idx_events_city_starts_at", "city", "starts_at"),
        db.Index("idx_events_status_starts_at", "status", "starts_at"),
    )


class EventRSVP(db.Model):
    __tablename__ = "event_rsvps"

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    status = db.Column(db.String(16), default="going")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    event = db.relationship("Event", backref=db.backref("rsvps", lazy=True))

    __table_args__ = (
        db.Index("idx_event_rsvps_event_id", "event_id"),
        db.Index("idx_event_rsvps_user_id", "user_id"),
        db.UniqueConstraint("event_id", "user_id", name="uq_event_rsvp"),
    )


class EventReport(db.Model):
    __tablename__ = "event_reports"

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False)
    reporter_user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    reason = db.Column(db.String(120), default="")
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    resolved_at = db.Column(db.DateTime)
    status = db.Column(db.String(16), default="open")

    event = db.relationship("Event", backref=db.backref("reports", lazy=True))

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))
