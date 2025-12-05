"""Auth routes for sign-up, sign-in, password reset, and logout."""

import secrets
import string
from typing import Optional
from urllib.parse import urlparse

import httpx
from flask import render_template, request, redirect, url_for, flash, current_app
from flask_login import login_user, logout_user, login_required, current_user
from app.models import User, Preference, Subscription
from app import db
from . import auth_bp
from .forms import RegisterForm, LoginForm, ForgotPasswordForm, ChangePasswordForm

def _safe_next(value: Optional[str]) -> Optional[str]:
    if value and urlparse(value).netloc == "":
        return value
    return None

def _generate_temp_password(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))

def _send_temp_password_email(recipient: str, temp_password: str) -> bool:
    cfg = current_app.config
    api_key = cfg.get("RESEND_API_KEY")
    sender = cfg.get("PASSWORD_RESET_SENDER")
    if not api_key or not sender:
        current_app.logger.warning("Resend not configured; cannot send password reset email to %s", recipient)
        return False
    message = (
        "Hi,\n\n"
        "We received a password reset request for your UpliftPal account.\n"
        f"Your temporary password is: {temp_password}\n\n"
        "Log in with this password, then update it from your account settings.\n"
        "If you did not request this reset, please contact support.\n\n"
        "- Team UpliftPal"
    )
    payload = {
        "from": sender,
        "to": [recipient],
        "subject": "Your temporary UpliftPal password",
        "text": message,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = httpx.post("https://api.resend.com/emails", json=payload, headers=headers, timeout=15.0)
    except httpx.HTTPError:
        current_app.logger.exception("Password reset email failed for %s", recipient)
        return False
    if response.status_code >= 400:
        current_app.logger.error(
            "Resend returned %s for password reset email to %s: %s",
            response.status_code,
            recipient,
            response.text,
        )
        return False
    return True

@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    form = RegisterForm()
    next_page = _safe_next(request.args.get("next")) or _safe_next(request.form.get("next"))
    if form.validate_on_submit():
        existing = User.query.filter((User.email == form.email.data) | (User.username == form.username.data)).first()
        if existing:
            flash("Looks like you already have an account. Please log in to continue.", "warning")
            login_url = url_for("auth.login")
            if next_page:
                login_url = url_for("auth.login", next=next_page)
            return redirect(login_url)
        u = User(username=form.username.data, email=form.email.data)
        u.set_password(form.password.data)
        db.session.add(u); db.session.commit()
        db.session.add_all([Preference(user_id=u.id), Subscription(user_id=u.id, is_premium=False)])
        db.session.commit()
        flash("Account created. Please log in.", "success")
        login_url = url_for("auth.login")
        if next_page:
            login_url = url_for("auth.login", next=next_page)
        return redirect(login_url)
    return render_template("auth/register.html", form=form, next_page=next_page)

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    next_page = _safe_next(request.args.get("next"))
    if form.validate_on_submit():
        u = User.query.filter_by(email=form.email.data).first()
        if not u or not u.check_password(form.password.data):
            return render_template("auth/login.html", form=form, error="Invalid credentials")
        login_user(u)
        if next_page and urlparse(next_page).netloc == "":
            return redirect(next_page)
        return redirect(url_for("dashboard"))
    return render_template("auth/login.html", form=form, next_page=next_page)

@auth_bp.route("/forgot", methods=["GET", "POST"])
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data).first()
        if not user:
            flash("If that email exists, a temporary password is on the way.", "info")
            return redirect(url_for("auth.login"))
        temp_password = _generate_temp_password()
        user.set_password(temp_password)
        email_sent = _send_temp_password_email(user.email, temp_password)
        if email_sent:
            db.session.commit()
            flash("Check your inbox for a temporary password.", "success")
            return redirect(url_for("auth.login"))
        db.session.rollback()
        flash("We could not send the reset email right now. Please contact support.", "danger")
    return render_template("auth/forgot_password.html", form=form)

@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Current password is incorrect.", "danger")
            return render_template("auth/change_password.html", form=form)
        current_user.set_password(form.new_password.data)
        db.session.commit()
        flash("Password updated. Use the new password next time you log in.", "success")
        return redirect(url_for("dashboard"))
    return render_template("auth/change_password.html", form=form)

@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("auth.login"))
