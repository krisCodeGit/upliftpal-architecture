"""Auth routes for sign-up, sign-in, verification, password reset, and logout."""

import secrets
import string
import threading
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlparse

import httpx
from flask import render_template, request, redirect, url_for, flash, current_app, session, make_response
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.security import check_password_hash as verify_hash, generate_password_hash

from app.models import (
    User,
    Preference,
    Subscription,
    EmailVerificationChallenge,
    EmailVerificationStatus,
)
from app import db
from app.audit import log_audit_event
from . import auth_bp
from .forms import (
    RegisterForm,
    LoginForm,
    ForgotPasswordForm,
    ChangePasswordForm,
    VerifyEmailCodeForm,
)

def _safe_next(value: Optional[str]) -> Optional[str]:
    if value and urlparse(value).netloc == "":
        return value
    return None

def _generate_temp_password(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))

def _generate_numeric_code(length: int = 6) -> str:
    digits = string.digits
    return "".join(secrets.choice(digits) for _ in range(length))

def _normalize_ticker_string(raw: str) -> str:
    return ",".join([t.strip().upper() for t in (raw or "").split(",") if t.strip()])

def _prefetch_dashboard_briefs(wealth_profile: str, wealth_tickers: str, health_goal: str, fitness_level: str) -> None:
    try:
        from app.ai import daily_wealth_brief, daily_health_brief
        daily_wealth_brief(wealth_profile, wealth_tickers, "login_prefetch")
    except Exception as exc:
        current_app.logger.warning("login prefetch wealth failed: %s", exc)
    try:
        from app.ai import daily_health_brief
        daily_health_brief(health_goal, fitness_level, "login_prefetch")
    except Exception as exc:
        current_app.logger.warning("login prefetch health failed: %s", exc)

def _verification_expiration_minutes() -> int:
    try:
        return int(current_app.config.get("EMAIL_VERIFY_EXPIRATION_MINUTES", 10))
    except (ValueError, TypeError):
        return 10

def _initialize_session_timeout_tracking(now: Optional[datetime] = None) -> None:
    current = now or datetime.utcnow()
    ts = int(current.timestamp())
    session.permanent = True
    session["auth_login_ts"] = ts
    session["auth_last_seen_ts"] = ts

def _clear_pending_verifications(user_id: int):
    EmailVerificationChallenge.query.filter(
        EmailVerificationChallenge.user_id == user_id,
        EmailVerificationChallenge.consumed_at.is_(None),
    ).delete(synchronize_session=False)

def _mark_user_verified(user: User):
    now = datetime.utcnow()
    status = user.verification_status
    if status:
        status.verified_at = now
    else:
        db.session.add(EmailVerificationStatus(user_id=user.id, verified_at=now))

def _complete_email_verification(challenge: EmailVerificationChallenge):
    challenge.consumed_at = datetime.utcnow()
    _mark_user_verified(challenge.user)
    _clear_pending_verifications(challenge.user_id)
    db.session.commit()

def _send_email_verification(user: User) -> bool:
    cfg = current_app.config
    api_key = cfg.get("RESEND_API_KEY")
    sender = cfg.get("SUPPORT_EMAIL") or cfg.get("PASSWORD_RESET_SENDER")
    if not api_key or not sender:
        current_app.logger.warning("Resend not configured; cannot send verification email to %s", user.email)
        return False
    expires_in = _verification_expiration_minutes()
    _clear_pending_verifications(user.id)
    code = _generate_numeric_code()
    challenge = EmailVerificationChallenge(
        user_id=user.id,
        token=secrets.token_urlsafe(32),
        code_hash=generate_password_hash(code, method="pbkdf2:sha256"),
        expires_at=datetime.utcnow() + timedelta(minutes=expires_in),
    )
    db.session.add(challenge)
    db.session.commit()
    verify_url = url_for("auth.verify_email", token=challenge.token, _external=True)
    first_name = (user.username or "").split()[0] if user.username else ""
    html_body = render_template(
        "email/email_verify_account.html",
        first_name=first_name,
        email=user.email,
        verify_url=verify_url,
        code=code,
        expires_in_minutes=expires_in,
        support_from=sender,
    )
    text_body = (
        f"Hi {first_name or 'there'},\n\n"
        "Confirm your UpliftPal email by opening this link:\n"
        f"{verify_url}\n\n"
        f"If the button in your email does not work, enter this code: {code}\n"
        f"This code expires in {expires_in} minutes.\n\n"
        "If you did not request this message, you can ignore it.\n"
        "- Team UpliftPal"
    )
    payload = {
        "from": sender,
        "to": [user.email],
        "subject": "Confirm your UpliftPal email",
        "html": html_body,
        "text": text_body,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = httpx.post("https://api.resend.com/emails", json=payload, headers=headers, timeout=15.0)
    except httpx.HTTPError:
        current_app.logger.exception("Verification email failed for %s", user.email)
        db.session.delete(challenge)
        db.session.commit()
        return False
    if response.status_code >= 400:
        current_app.logger.error(
            "Resend returned %s for verification email to %s: %s",
            response.status_code,
            user.email,
            response.text,
        )
        db.session.delete(challenge)
        db.session.commit()
        return False
    return True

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
        email_value = form.email.data.strip().lower()
        username_value = form.first_name.data.strip()
        existing = User.query.filter((User.email == email_value) | (User.username == username_value)).first()
        if existing:
            flash("Looks like you already have an account. Please log in to continue.", "warning")
            login_url = url_for("auth.login")
            if next_page:
                login_url = url_for("auth.login", next=next_page)
            return redirect(login_url)
        u = User(username=username_value, email=email_value)
        u.set_password(form.password.data)
        db.session.add(u)
        db.session.flush()
        db.session.add_all([Preference(user_id=u.id), Subscription(user_id=u.id, is_premium=False)])
        db.session.commit()
        verification_sent = _send_email_verification(u)
        if verification_sent:
            flash("Account created ✔️ Check your email for a quick verification link.", "success")
        else:
            flash("Account created ✔️ but we couldn't send the verification email. Contact support if this continues.", "warning")
        login_url = url_for("auth.login", just_registered="1")
        if next_page:
            login_url = url_for("auth.login", next=next_page, just_registered="1")
        return redirect(login_url)
    return render_template("auth/register.html", form=form, next_page=next_page)

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    next_page = _safe_next(request.args.get("next"))
    if form.validate_on_submit():
        email_value = form.username.data.strip().lower()
        u = User.query.filter_by(email=email_value).first()
        if not u or not u.check_password(form.password.data):
            return render_template("auth/login.html", form=form, error="Invalid credentials")
        if not u.email_verified:
            _send_email_verification(u)
            flash("Please verify your email first. We just sent you a new verification link.", "warning")
            return render_template(
                "auth/login.html",
                form=form,
                error="Your email is not verified yet. Check your inbox for the link.",
                next_page=next_page,
            )
        now = datetime.utcnow()
        if u.is_deactivated:
            if u.delete_after and u.delete_after <= now:
                return render_template(
                    "auth/login.html",
                    form=form,
                    error="Account closed. Please contact support to reactivate.",
                    next_page=next_page,
                )
            u.is_deactivated = False
            u.deactivated_at = None
            u.delete_after = None
            db.session.commit()
            flash("Welcome back! Your account is reactivated.", "success")
        login_user(u)
        _initialize_session_timeout_tracking(now)
        if u.first_login_at is None:
            u.first_login_at = now
            session["first_look_prompt"] = True
        u.last_login_at = now
        db.session.commit()
        prefs = u.preferences
        wealth_profile = (prefs.wealth_profile if prefs and prefs.wealth_profile else "foundation")
        wealth_profile = wealth_profile.strip().lower()
        if wealth_profile not in {"foundation", "operator"}:
            wealth_profile = "foundation"
        default_focus = "NVDA,TSLA,MSFT,SPY,QQQ"
        wealth_focus = default_focus
        if prefs and prefs.wealth_focus:
            wealth_focus = prefs.wealth_focus
        normalized_focus = _normalize_ticker_string(wealth_focus)
        wealth_tickers = "" if normalized_focus == _normalize_ticker_string(default_focus) else normalized_focus
        health_goal = (prefs.health_goal if prefs and prefs.health_goal else "recomp") or "recomp"
        fitness_level = (prefs.fitness_level if prefs and prefs.fitness_level else "intermediate") or "intermediate"
        threading.Thread(
            target=_prefetch_dashboard_briefs,
            args=(wealth_profile, wealth_tickers, health_goal, fitness_level),
            daemon=True,
        ).start()
        ip_address = request.headers.get("X-Forwarded-For", request.remote_addr)
        log_audit_event(
            "login.success",
            user=u,
            metadata={
                "ip": ip_address,
                "user_agent": request.headers.get("User-Agent", ""),
            },
        )

        # Determine redirect target
        if u.first_login_at == now:
            redirect_target = url_for("onboarding.future_self_prompt")
        elif next_page and urlparse(next_page).netloc == "":
            redirect_target = next_page
        else:
            redirect_target = url_for("dashboard")

        # Set returning user cookie and homepage version
        resp = make_response(redirect(redirect_target))
        resp.set_cookie('upliftpal_returning', 'true', max_age=31536000)  # 1 year
        asset_version = current_app.config.get('ASSET_VERSION', '1.0.0')
        resp.set_cookie('homepage_version', asset_version, max_age=31536000)  # 1 year
        return resp
    return render_template("auth/login.html", form=form, next_page=next_page)

@auth_bp.route("/forgot", methods=["GET", "POST"])
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email_value = form.email.data.strip().lower()
        user = User.query.filter_by(email=email_value).first()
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

@auth_bp.route("/verify-email")
def verify_email():
    token = request.args.get("token", "").strip()
    if not token:
        flash("Verification link is missing.", "danger")
        return redirect(url_for("auth.login"))
    challenge = EmailVerificationChallenge.query.filter_by(token=token).first()
    if not challenge:
        flash("That verification link is invalid. Please request a new one.", "danger")
        return redirect(url_for("auth.login"))
    if challenge.consumed_at:
        flash("Your email is already verified. Please log in.", "info")
        return redirect(url_for("auth.login"))
    if challenge.expires_at < datetime.utcnow():
        flash("That verification link expired. We just sent a new email.", "warning")
        _send_email_verification(challenge.user)
        return redirect(url_for("auth.login"))
    _complete_email_verification(challenge)
    login_user(challenge.user)
    now = datetime.utcnow()
    _initialize_session_timeout_tracking(now)
    if challenge.user.first_login_at is None:
        challenge.user.first_login_at = now
        session["first_look_prompt"] = True
    challenge.user.last_login_at = now
    db.session.commit()
    flash("Your email has been verified. Welcome to UpliftPal!", "success")

    # Set returning user cookie and homepage version
    resp = make_response(redirect(url_for("onboarding.future_self_prompt")))
    resp.set_cookie('upliftpal_returning', 'true', max_age=31536000)  # 1 year
    asset_version = current_app.config.get('ASSET_VERSION', '1.0.0')
    resp.set_cookie('homepage_version', asset_version, max_age=31536000)  # 1 year
    return resp

@auth_bp.route("/verify-email/code", methods=["GET", "POST"])
def verify_email_code():
    form = VerifyEmailCodeForm()
    if form.validate_on_submit():
        email_value = form.email.data.strip().lower()
        code_value = form.code.data.strip()
        user = User.query.filter_by(email=email_value).first()
        if not user:
            flash("If that account exists, we just sent a new verification email.", "info")
            return redirect(url_for("auth.verify_email_code"))
        if user.email_verified:
            flash("That email is already verified. Please sign in.", "info")
            return redirect(url_for("auth.login"))
        challenge = (
            EmailVerificationChallenge.query.filter(
                EmailVerificationChallenge.user_id == user.id,
                EmailVerificationChallenge.consumed_at.is_(None),
            )
            .order_by(EmailVerificationChallenge.created_at.desc())
            .first()
        )
        now = datetime.utcnow()
        if not challenge or challenge.expires_at < now:
            flash("That code expired. We sent a new verification email to you.", "warning")
            _send_email_verification(user)
            return redirect(url_for("auth.verify_email_code"))
        if not verify_hash(challenge.code_hash, code_value):
            flash("That code is incorrect. Double-check it or request another email.", "danger")
            return redirect(url_for("auth.verify_email_code"))
        _complete_email_verification(challenge)
        login_user(user)
        now = datetime.utcnow()
        _initialize_session_timeout_tracking(now)
        if user.first_login_at is None:
            user.first_login_at = now
            session["first_look_prompt"] = True
        user.last_login_at = now
        db.session.commit()
        flash("Your email is verified.", "success")

        # Set returning user cookie and homepage version
        resp = make_response(redirect(url_for("onboarding.future_self_prompt")))
        resp.set_cookie('upliftpal_returning', 'true', max_age=31536000)  # 1 year
        asset_version = current_app.config.get('ASSET_VERSION', '1.0.0')
        resp.set_cookie('homepage_version', asset_version, max_age=31536000)  # 1 year
        return resp
    return render_template("auth/verify_email_code.html", form=form)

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
    session.pop("auth_login_ts", None)
    session.pop("auth_last_seen_ts", None)
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("auth.login"))
