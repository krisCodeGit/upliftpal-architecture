"""Stripe checkout helpers for premium upgrades."""

import os
from datetime import datetime, timedelta

import httpx
import stripe
from flask import render_template, request, redirect, url_for, flash, current_app
from flask_login import login_required, current_user

from app import db
from app.models import User, Subscription
from . import payments_bp

ONE_TIME_PREMIUM_DAYS = 30

@payments_bp.record_once
def _stripe_setup(state):
    # Configure Stripe key once when the blueprint registers
    stripe.api_key = state.app.config.get("STRIPE_SECRET_KEY") or os.getenv("STRIPE_SECRET_KEY", "")

@payments_bp.route("/checkout")
@login_required
def checkout():
    env_price = os.getenv("PREMIUM_PRICE_ID", "")
    price_id = request.args.get("price_id") or env_price
    if not price_id:
        flash("Stripe price id not configured.", "warning")
        return redirect(url_for("dashboard"))
    try:
        price = stripe.Price.retrieve(price_id)
    except Exception as exc:
        current_app.logger.error("Stripe price lookup failed id=%s error=%s", price_id, exc)
        flash("Stripe price lookup failed. Please try again in a moment.", "danger")
        return redirect(url_for("dashboard"))
    mode = "subscription" if (price or {}).get("type") == "recurring" else "payment"
    metadata = {"user_id": str(current_user.id)}
    customer_email = current_user.email or None
    session_kwargs = {
        "mode": mode,
        "line_items": [{"price": price_id, "quantity": 1}],
        "client_reference_id": str(current_user.id),
        "metadata": metadata,
        "success_url": request.url_root.rstrip("/") + url_for("payments.success"),
        "cancel_url": request.url_root.rstrip("/") + url_for("payments.cancel"),
    }
    if customer_email:
        session_kwargs["customer_email"] = customer_email
    if mode == "subscription":
        session_kwargs["subscription_data"] = {"metadata": metadata}
    else:
        session_kwargs["payment_intent_data"] = {"metadata": metadata}
    try:
        session = stripe.checkout.Session.create(
            **session_kwargs,
        )
    except Exception as exc:
        current_app.logger.error("Stripe checkout session failed mode=%s price=%s error=%s", mode, price_id, exc)
        flash("Stripe checkout failed to start. Please try again shortly.", "danger")
        return redirect(url_for("dashboard"))
    return redirect(session.url, code=303)

@payments_bp.route("/upgrade")
@login_required
def upgrade():
    """Simplified, focused upgrade page — no settings clutter."""
    subscription = current_user.subscription
    is_premium = bool(subscription and subscription.is_active())
    has_active_subscription = bool(subscription and subscription.stripe_sub_id and subscription.is_active())
    premium_status_label = None
    if is_premium and subscription.current_period_end:
        now = datetime.utcnow()
        seconds_left = max(0, (subscription.current_period_end - now).total_seconds())
        days_left = max(1, int(seconds_left // 86400 + (1 if seconds_left % 86400 else 0)))
        if subscription.stripe_sub_id:
            premium_status_label = f"Renews in {days_left} days"
        else:
            premium_status_label = f"{days_left} days left"
    return render_template(
        "payments/upgrade.html",
        premium_default_price_id=os.getenv("PREMIUM_PRICE_ID", ""),
        recurring_price_id=os.getenv("RECURRING_PRICE_ID", ""),
        is_premium=is_premium,
        has_active_subscription=has_active_subscription,
        premium_status_label=premium_status_label,
    )

@payments_bp.route("/success")
@login_required
def success():
    return render_template("payments/success.html")

@payments_bp.route("/cancel")
@login_required
def cancel():
    subscription = current_user.subscription
    is_premium = bool(subscription and subscription.is_active())
    premium_status_label = None
    if is_premium and subscription.current_period_end:
        now = datetime.utcnow()
        seconds_left = max(0, (subscription.current_period_end - now).total_seconds())
        days_left = max(1, int(seconds_left // 86400 + (1 if seconds_left % 86400 else 0)))
        premium_status_label = f"Premium remains active for {days_left} more day{'s' if days_left != 1 else ''}."
    return render_template(
        "payments/cancel.html",
        is_premium=is_premium,
        premium_status_label=premium_status_label,
    )


@payments_bp.route("/portal")
@login_required
def portal():
    subscription = current_user.subscription
    if not subscription or not subscription.stripe_customer_id:
        flash("No billing profile found yet. Please contact support if this looks wrong.", "warning")
        return redirect(url_for("settings.settings_home"))
    try:
        session = stripe.billing_portal.Session.create(
            customer=subscription.stripe_customer_id,
            return_url=request.url_root.rstrip("/") + url_for("settings.settings_home"),
        )
    except Exception as exc:
        current_app.logger.error("Stripe billing portal session failed customer=%s error=%s", subscription.stripe_customer_id, exc)
        flash("Unable to open billing portal right now. Please try again shortly.", "warning")
        return redirect(url_for("settings.settings_home"))
    return redirect(session.url, code=303)


def _parse_user_id(value):
    if not value:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _lookup_user_from_payload(payload):
    user_id = _parse_user_id(payload.get("client_reference_id"))
    if not user_id:
        user_id = _parse_user_id((payload.get("metadata") or {}).get("user_id"))
    if not user_id:
        customer_details = payload.get("customer_details") or {}
        email = payload.get("customer_email") or customer_details.get("email")
        if email:
            user = User.query.filter_by(email=email).first()
            return user
        return None
    return User.query.get(user_id)


def _get_subscription_for_user(user, create_if_missing=True):
    if not user:
        return None
    subscription = Subscription.query.filter_by(user_id=user.id).first()
    if subscription or not create_if_missing:
        return subscription
    subscription = Subscription(user_id=user.id, is_premium=False)
    db.session.add(subscription)
    return subscription


def _apply_subscription_update(subscription, is_premium=None, stripe_customer_id=None, stripe_sub_id=None, period_end=None):
    if not subscription:
        return False
    changed = False
    if is_premium is not None and subscription.is_premium != is_premium:
        subscription.is_premium = is_premium
        changed = True
    if stripe_customer_id and subscription.stripe_customer_id != stripe_customer_id:
        subscription.stripe_customer_id = stripe_customer_id
        changed = True
    if stripe_sub_id and subscription.stripe_sub_id != stripe_sub_id:
        subscription.stripe_sub_id = stripe_sub_id
        changed = True
    if period_end is not None:
        if isinstance(period_end, (int, float)):
            period_end = datetime.utcfromtimestamp(period_end)
        if subscription.current_period_end != period_end:
            subscription.current_period_end = period_end
            changed = True
    return changed


def _one_time_period_end():
    return datetime.utcnow() + timedelta(days=ONE_TIME_PREMIUM_DAYS)


def _notify_support_new_premium(user, plan_type):
    """Send an email to support when a user upgrades to premium."""
    cfg = current_app.config
    api_key = cfg.get("RESEND_API_KEY")
    sender = cfg.get("SUPPORT_EMAIL") or cfg.get("PASSWORD_RESET_SENDER")
    support_to = os.getenv("SUPPORT", "support@upliftpal.com")
    sales_to = os.getenv("SALES", "")
    recipients = [r for r in [support_to, sales_to] if r]
    if not api_key or not sender or not recipients:
        current_app.logger.warning("Resend not configured; skipping premium notification for user %s", user.id)
        return
    name = user.username or user.email
    subject = f"New Premium Member: {name} ({plan_type})"
    body = (
        f"New premium subscription!\n\n"
        f"User: {name}\n"
        f"Email: {user.email}\n"
        f"User ID: {user.id}\n"
        f"Plan: {plan_type}\n"
        f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n"
    )
    payload = {
        "from": sender,
        "to": recipients,
        "subject": subject,
        "text": body,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        resp = httpx.post("https://api.resend.com/emails", json=payload, headers=headers, timeout=10.0)
        if resp.status_code >= 400:
            current_app.logger.error("Premium notification email failed status=%s body=%s", resp.status_code, resp.text)
    except Exception:
        current_app.logger.exception("Premium notification email error for user %s", user.id)


def _handle_checkout_completed(payload):
    user = _lookup_user_from_payload(payload)
    if not user:
        current_app.logger.warning("Stripe webhook: checkout session missing user ref id=%s", payload.get("id"))
        return False
    subscription = _get_subscription_for_user(user)
    stripe_customer_id = payload.get("customer")
    stripe_sub_id = payload.get("subscription")
    period_end = None
    mode = payload.get("mode")
    if mode == "payment":
        if payload.get("payment_status") != "paid":
            return False
        period_end = _one_time_period_end()
    plan_type = "Auto-renew monthly" if mode == "subscription" else "One-time 30 days"
    result = _apply_subscription_update(
        subscription,
        is_premium=True,
        stripe_customer_id=stripe_customer_id,
        stripe_sub_id=stripe_sub_id,
        period_end=period_end,
    )
    if result:
        _notify_support_new_premium(user, plan_type)
    return result


def _find_subscription_by_stripe_ids(customer_id=None, sub_id=None):
    if sub_id:
        subscription = Subscription.query.filter_by(stripe_sub_id=sub_id).first()
        if subscription:
            return subscription
    if customer_id:
        return Subscription.query.filter_by(stripe_customer_id=customer_id).first()
    return None


def _handle_payment_intent_succeeded(payload):
    metadata = payload.get("metadata") or {}
    user = None
    user_id = _parse_user_id(metadata.get("user_id"))
    if user_id:
        user = User.query.get(user_id)
    if not user:
        receipt_email = payload.get("receipt_email")
        if receipt_email:
            user = User.query.filter_by(email=receipt_email).first()
    if not user:
        current_app.logger.warning("Stripe webhook: payment_intent missing user reference id=%s", payload.get("id"))
        return False
    subscription = _get_subscription_for_user(user)
    stripe_customer_id = payload.get("customer")
    return _apply_subscription_update(
        subscription,
        is_premium=True,
        stripe_customer_id=stripe_customer_id,
        period_end=_one_time_period_end(),
    )


def _handle_subscription_event(payload):
    stripe_customer_id = payload.get("customer")
    stripe_sub_id = payload.get("id")
    subscription = _find_subscription_by_stripe_ids(stripe_customer_id, stripe_sub_id)
    if not subscription:
        user = _lookup_user_from_payload(payload)
        subscription = _get_subscription_for_user(user)
    status = (payload.get("status") or "").lower()
    is_premium = status in {"active", "trialing"}
    period_end = payload.get("current_period_end")
    return _apply_subscription_update(
        subscription,
        is_premium=is_premium,
        stripe_customer_id=stripe_customer_id,
        stripe_sub_id=stripe_sub_id,
        period_end=period_end,
    )


@payments_bp.route("/webhook", methods=["POST"])
def webhook():
    webhook_secret = current_app.config.get("STRIPE_WEBHOOK_SECRET") or os.getenv("STRIPE_WEBHOOK_SECRET", "")
    if not webhook_secret:
        current_app.logger.error("Stripe webhook secret is not configured.")
        return "Webhook secret not configured", 500
    payload = request.get_data()
    sig_header = request.headers.get("Stripe-Signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
    except ValueError:
        current_app.logger.warning("Stripe webhook invalid payload")
        return "Invalid payload", 400
    except stripe.error.SignatureVerificationError:
        current_app.logger.warning("Stripe webhook invalid signature")
        return "Invalid signature", 400

    event_type = event.get("type")
    data_object = (event.get("data") or {}).get("object") or {}
    handled = False
    if event_type == "checkout.session.completed":
        handled = _handle_checkout_completed(data_object)
    elif event_type == "checkout.session.async_payment_succeeded":
        handled = _handle_checkout_completed(data_object)
    elif event_type == "payment_intent.succeeded":
        handled = _handle_payment_intent_succeeded(data_object)
    elif event_type in {"customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"}:
        handled = _handle_subscription_event(data_object)

    if handled:
        db.session.commit()
    return "", 200
