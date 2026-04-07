"""Oura Ring API v2 provider — OAuth2 flow + daily data fetching."""

import os
import logging
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx

from app.wearables.encryption import encrypt_token, decrypt_token

logger = logging.getLogger("upliftpal.wearables")

OURA_AUTH_URL = "https://cloud.ouraring.com/oauth/authorize"
OURA_TOKEN_URL = "https://api.ouraring.com/oauth/token"
OURA_API_BASE = "https://api.ouraring.com/v2/usercollection"

# Scopes: daily (readiness + sleep + HRV via contributors), stress
OURA_SCOPES = "daily stress"
HTTPX_TIMEOUT = 15.0


def build_auth_url(state_token: str) -> str:
    """Build the Oura OAuth2 authorization URL."""
    client_id = os.getenv("OURA_CLIENT_ID", "")
    redirect_uri = os.getenv("OURA_REDIRECT_URI", "")
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": OURA_SCOPES,
        "state": state_token,
    }
    return f"{OURA_AUTH_URL}?{urlencode(params)}"


def exchange_code(code: str) -> dict:
    """Exchange authorization code for access + refresh tokens.

    Returns: {"access_token": str, "refresh_token": str, "expires_in": int}
    Raises: httpx.HTTPStatusError on failure.
    """
    client_id = os.getenv("OURA_CLIENT_ID", "")
    client_secret = os.getenv("OURA_CLIENT_SECRET", "")
    redirect_uri = os.getenv("OURA_REDIRECT_URI", "")

    logger.info(
        "Oura token exchange: client_id=%s... secret_len=%d redirect=%s code=%s...",
        client_id[:8] if client_id else "EMPTY",
        len(client_secret),
        redirect_uri,
        code[:8] if code else "EMPTY",
    )

    resp = httpx.post(
        OURA_TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        auth=(client_id, client_secret),
        timeout=HTTPX_TIMEOUT,
    )
    if resp.status_code != 200:
        logger.error("Oura token response: status=%d body=%s", resp.status_code, resp.text)
    resp.raise_for_status()
    data = resp.json()
    return {
        "access_token": data.get("access_token", ""),
        "refresh_token": data.get("refresh_token", ""),
        "expires_in": data.get("expires_in", 86400),
    }


def refresh_access_token(connection) -> bool:
    """Refresh an expired Oura access token. Updates the connection in place.

    Returns True on success, False on failure.
    """
    from app import db

    client_id = os.getenv("OURA_CLIENT_ID", "")
    client_secret = os.getenv("OURA_CLIENT_SECRET", "")
    current_refresh = decrypt_token(connection.refresh_token or "")

    if not current_refresh:
        logger.warning("No refresh token for connection %s", connection.id)
        return False

    try:
        resp = httpx.post(
            OURA_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": current_refresh,
            },
            auth=(client_id, client_secret),
            timeout=HTTPX_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        connection.access_token = encrypt_token(data["access_token"])
        connection.refresh_token = encrypt_token(data.get("refresh_token", current_refresh))
        connection.token_expires_at = datetime.utcnow() + timedelta(
            seconds=data.get("expires_in", 86400)
        )
        db.session.commit()
        return True
    except Exception as exc:
        logger.error("Token refresh failed for connection %s: %s", connection.id, exc)
        return False


def _authed_get(connection, url: str, params: dict = None) -> dict:
    """Make an authenticated GET request, refreshing token if needed."""
    token = decrypt_token(connection.access_token or "")
    headers = {"Authorization": f"Bearer {token}"}

    resp = httpx.get(url, headers=headers, params=params, timeout=HTTPX_TIMEOUT)

    # If 401, try token refresh once
    if resp.status_code == 401:
        if refresh_access_token(connection):
            token = decrypt_token(connection.access_token or "")
            headers = {"Authorization": f"Bearer {token}"}
            resp = httpx.get(url, headers=headers, params=params, timeout=HTTPX_TIMEOUT)

    resp.raise_for_status()
    return resp.json()


def fetch_daily_data(connection, start_date: str, end_date: str) -> list:
    """Fetch readiness, sleep, stress, and activity data from Oura for a date range.

    Args:
        connection: WearableConnection instance
        start_date: "YYYY-MM-DD"
        end_date: "YYYY-MM-DD"

    Returns: list of dicts, one per day, with normalized fields:
        {date, readiness_score, sleep_score, activity_score, hrv_balance,
         resting_hr, stress_pct}
    """
    params = {"start_date": start_date, "end_date": end_date}

    # Fetch from 4 endpoints
    try:
        readiness_resp = _authed_get(
            connection, f"{OURA_API_BASE}/daily_readiness", params
        )
        sleep_resp = _authed_get(
            connection, f"{OURA_API_BASE}/daily_sleep", params
        )
        stress_resp = _authed_get(
            connection, f"{OURA_API_BASE}/daily_stress", params
        )
        activity_resp = _authed_get(
            connection, f"{OURA_API_BASE}/daily_activity", params
        )
    except Exception as exc:
        logger.error("Oura API fetch failed: %s", exc)
        return []

    # Index by date for merging
    readiness_by_date = {}
    for item in readiness_resp.get("data", []):
        day = item.get("day", "")
        contributors = item.get("contributors", {})
        readiness_by_date[day] = {
            "readiness_score": item.get("score"),
            "hrv_balance": contributors.get("hrv_balance"),
            "resting_hr": contributors.get("resting_heart_rate"),
        }

    sleep_by_date = {}
    for item in sleep_resp.get("data", []):
        day = item.get("day", "")
        sleep_by_date[day] = {"sleep_score": item.get("score")}

    stress_by_date = {}
    for item in stress_resp.get("data", []):
        day = item.get("day", "")
        stress_by_date[day] = {"stress_pct": item.get("stress_high", 0)}

    activity_by_date = {}
    for item in activity_resp.get("data", []):
        day = item.get("day", "")
        activity_by_date[day] = {"activity_score": item.get("score")}

    # Merge all dates
    all_dates = (
        set(readiness_by_date) | set(sleep_by_date)
        | set(stress_by_date) | set(activity_by_date)
    )
    results = []
    for day in sorted(all_dates):
        r = readiness_by_date.get(day, {})
        s = sleep_by_date.get(day, {})
        st = stress_by_date.get(day, {})
        a = activity_by_date.get(day, {})
        results.append({
            "date": day,
            "readiness_score": r.get("readiness_score"),
            "sleep_score": s.get("sleep_score"),
            "activity_score": a.get("activity_score"),
            "hrv_balance": r.get("hrv_balance"),
            "resting_hr": r.get("resting_hr"),
            "stress_pct": st.get("stress_pct", 0),
        })

    return results
