"""Database models for users, preferences, and subscriptions."""

from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from app import db, login_manager


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    preferences = db.relationship("Preference", backref="user", uselist=False)
    subscription = db.relationship("Subscription", backref="user", uselist=False)
    verification_status = db.relationship("EmailVerificationStatus", backref="user", uselist=False)
    audit_events = db.relationship("AuditEvent", backref="user", lazy=True)

    def set_password(self, password):
        # Explicitly use pbkdf2 since macOS system Python lacks hashlib.scrypt
        self.password_hash = generate_password_hash(password, method="pbkdf2:sha256")

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def email_verified(self):
        return self.verification_status is not None


class Preference(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    wealth_focus = db.Column(db.String(128), default="NVDA,TSLA,MSFT,SPY,QQQ")
    swing_watchlist = db.Column(db.String(128), default="SMCI,LLY,AVGO,XLE,XLF")
    long_watchlist = db.Column(db.String(128), default="VTI,VOO,XLK,LLY,MSFT")
    health_goal = db.Column(db.String(128), default="recomp")
    fitness_level = db.Column(db.String(64), default="intermediate")
    target_weight = db.Column(db.Float, default=180.0)
    projection_weeks = db.Column(db.Integer, default=12)
    gender = db.Column(db.String(32), default="")

class Subscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    is_premium = db.Column(db.Boolean, default=False)
    stripe_customer_id = db.Column(db.String(128))
    stripe_sub_id = db.Column(db.String(128))
    current_period_end = db.Column(db.DateTime)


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

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))
