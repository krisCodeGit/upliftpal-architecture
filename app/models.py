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

    def set_password(self, password):
        # Explicitly use pbkdf2 since macOS system Python lacks hashlib.scrypt
        self.password_hash = generate_password_hash(password, method="pbkdf2:sha256")

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Preference(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    wealth_focus = db.Column(db.String(128), default="NVDA,TSLA,MSFT,SPY,QQQ")
    swing_watchlist = db.Column(db.String(128), default="SMCI,LLY,AVGO,XLE,XLF")
    long_watchlist = db.Column(db.String(128), default="VTI,VOO,XLK,LLY,MSFT")
    health_goal = db.Column(db.String(128), default="recomp")
    fitness_level = db.Column(db.String(64), default="intermediate")

class Subscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    is_premium = db.Column(db.Boolean, default=False)
    stripe_customer_id = db.Column(db.String(128))
    stripe_sub_id = db.Column(db.String(128))
    current_period_end = db.Column(db.DateTime)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))
