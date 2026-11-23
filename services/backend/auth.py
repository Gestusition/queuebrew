"""Google sign-in, sessions, and role checks.

Two Google flows are supported:
- Redirect flow for origins Google accepts as redirect URIs (localhost or HTTPS hosts).
- Device flow for phones that open the apps through a LAN IP over plain HTTP, which Google
  does not accept as a redirect URI. The phone shows a code to confirm at google.com/device.
"""

import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from threading import Lock
from typing import Literal

import clock
from config import (
    ADMIN_EMAILS,
    ALLOWED_EMAIL_DOMAINS,
    AUTH_DEV_LOGIN,
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    GOOGLE_DEVICE_CLIENT_ID,
    GOOGLE_DEVICE_CLIENT_SECRET,
    PUBLIC_ORIGINS,
    SENSOR_TOKEN,
    SESSION_DAYS,
)
from database import connection, utc_now
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from ratelimit import ADMIN_WRITE, by_user, limit_auth, limit_device_poll

router = APIRouter()
COOKIE = "queuebrew_session"
STATE_COOKIE = "queuebrew_oauth_state"
GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_DEVICE_CODE = "https://oauth2.googleapis.com/device/code"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
ROLE_RANK = {"student": 0, "staff": 1, "admin": 2}
Role = Literal["student", "staff", "admin"]

_pending_lock = Lock()
_oauth_states: dict[str, tuple[str, str, float]] = {}
_device_logins: dict[str, dict] = {}


def google_redirect_enabled() -> bool:
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)


def google_device_enabled() -> bool:
    return bool(GOOGLE_DEVICE_CLIENT_ID and GOOGLE_DEVICE_CLIENT_SECRET)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def safe_next(value: str | None) -> str:
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value[:512]


def is_secure(request: Request, origin: str | None = None) -> bool:
    origin = origin or request.headers.get("origin", "")
    return origin.startswith("https://") or request.headers.get("x-forwarded-proto", "") == "https"


def user_payload(row) -> dict:
    return {"email": row["email"], "name": row["name"], "picture": row["picture"], "role": row["role"]}


def current_user(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with connection() as db:
        row = db.execute(
            """SELECT users.email, users.name, users.picture, users.role, sessions.expires_at
               FROM sessions JOIN users ON users.email = sessions.email
               WHERE sessions.token_hash = ?""",
            (token_hash(token),),
        ).fetchone()
    if row is None or datetime.fromisoformat(row["expires_at"]) <= datetime.fromisoformat(utc_now()):
        return None
    return user_payload(row)


def require_user(request: Request) -> dict:
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user


def require_role(role: Role):
    def dependency(user: dict = Depends(require_user)) -> dict:
        if ROLE_RANK[user["role"]] < ROLE_RANK[role]:
            raise HTTPException(status_code=403, detail=f"{role.title()} access required")
        return user

    return dependency


require_staff = require_role("staff")
require_admin = require_role("admin")
limit_admin_write = by_user(ADMIN_WRITE, require_user)


def require_sensor(request: Request) -> None:
    if not SENSOR_TOKEN:
        return
    supplied = request.headers.get("x-sensor-token", "")
    if not hmac.compare_digest(supplied.encode("utf-8"), SENSOR_TOKEN.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Sensor token required")


def email_allowed(email: str) -> bool:
    if not ALLOWED_EMAIL_DOMAINS or email in ADMIN_EMAILS:
        return True
    return email.rsplit("@", 1)[-1] in ALLOWED_EMAIL_DOMAINS


def sign_in(email: str, name: str, picture: str, requested_role: Role | None = None) -> tuple[str, dict]:
    email = email.strip().lower()
    if not email_allowed(email):
        raise HTTPException(status_code=403, detail="This email domain is not allowed")
    now = utc_now()
    with connection() as db:
        existing = db.execute("SELECT role FROM users WHERE email = ?", (email,)).fetchone()
        # Roles are managed in Admin settings; ADMIN_EMAILS only seeds the first admins.
        if existing:
            role = existing["role"]
        elif email in ADMIN_EMAILS:
            role = "admin"
        else:
            role = requested_role or "student"
        db.execute(
            """INSERT INTO users(email, name, picture, role, created_at, last_login_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(email) DO UPDATE SET name = excluded.name, picture = excluded.picture,
                 role = excluded.role, last_login_at = excluded.last_login_at""",
            (email, name[:120], picture[:500], role, now, now),
        )
        token = secrets.token_urlsafe(32)
        expires = clock.iso(datetime.fromisoformat(now) + timedelta(days=SESSION_DAYS))
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        db.execute(
            "INSERT INTO sessions(token_hash, email, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash(token), email, now, expires),
        )
        row = db.execute("SELECT email, name, picture, role FROM users WHERE email = ?", (email,)).fetchone()
    return token, user_payload(row)


def set_session_cookie(response, token: str, secure: bool) -> None:
    response.set_cookie(
        COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=secure, path="/"
    )


def google_post(url: str, fields: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except ValueError:
            return error.code, {}


def google_profile(access_token: str) -> dict:
    request = urllib.request.Request(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {access_token}"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            profile = json.loads(response.read())
    except (urllib.error.URLError, ValueError) as error:
        raise HTTPException(status_code=502, detail="Google profile request failed") from error
    if not profile.get("email") or not profile.get("email_verified"):
        raise HTTPException(status_code=403, detail="A verified Google email is required")
    return profile


def prune_pending() -> None:
    now = time.monotonic()
    for key in [key for key, value in _oauth_states.items() if value[2] < now]:
        del _oauth_states[key]
    for key in [key for key, value in _device_logins.items() if value["expires"] < now]:
        del _device_logins[key]


def ensure_bootstrap_admins() -> None:
    """Create ADMIN_EMAILS accounts as admins once; later role changes in Admin settings stick."""
    now = utc_now()
    with connection() as db:
        for email in sorted(ADMIN_EMAILS):
            db.execute(
                "INSERT INTO users(email, role, created_at) VALUES (?, 'admin', ?) ON CONFLICT(email) DO NOTHING",
                (email, now),
            )


@router.get("/api/auth/session")
def session(request: Request):
    return {
        "user": current_user(request),
        "providers": {
            "google": google_redirect_enabled(),
            "googleDevice": google_device_enabled(),
        },
        "redirectOrigins": PUBLIC_ORIGINS if google_redirect_enabled() else [],
    }


@router.get("/api/auth/google/login", dependencies=[Depends(limit_auth)])
def google_login(origin: str = Query(max_length=200), next: str = Query(default="/", max_length=512)):
    if not google_redirect_enabled():
        raise HTTPException(status_code=503, detail="Google sign-in is not configured")
    origin = origin.rstrip("/")
    if origin not in PUBLIC_ORIGINS:
        raise HTTPException(status_code=400, detail="This address cannot use the Google redirect flow")
    state = secrets.token_urlsafe(24)
    with _pending_lock:
        prune_pending()
        _oauth_states[state] = (origin, safe_next(next), time.monotonic() + 600)
    query = urllib.parse.urlencode(
        {
            "client_id": GOOGLE_CLIENT_ID,
            "redirect_uri": f"{origin}/api/auth/google/callback",
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "prompt": "select_account",
        }
    )
    response = RedirectResponse(f"{GOOGLE_AUTHORIZE}?{query}", status_code=302)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax", path="/api/auth")
    return response


@router.get("/api/auth/google/callback", dependencies=[Depends(limit_auth)])
def google_callback(
    request: Request,
    state: str = Query(max_length=200),
    code: str | None = Query(default=None, max_length=2048),
    error: str | None = Query(default=None, max_length=200),
):
    with _pending_lock:
        prune_pending()
        pending = _oauth_states.pop(state, None)
    if pending is None or not hmac.compare_digest(request.cookies.get(STATE_COOKIE, ""), state):
        return RedirectResponse("/?signin=expired", status_code=302)
    origin, next_path, _ = pending
    if error or not code:
        return RedirectResponse(f"{next_path}{'&' if '?' in next_path else '?'}signin=cancelled", status_code=302)
    status, tokens = google_post(
        GOOGLE_TOKEN,
        {
            "code": code,
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": f"{origin}/api/auth/google/callback",
            "grant_type": "authorization_code",
        },
    )
    if status != 200 or "access_token" not in tokens:
        return RedirectResponse("/?signin=failed", status_code=302)
    profile = google_profile(tokens["access_token"])
    token, _ = sign_in(profile["email"], profile.get("name", ""), profile.get("picture", ""))
    response = RedirectResponse(next_path, status_code=302)
    set_session_cookie(response, token, origin.startswith("https://"))
    response.delete_cookie(STATE_COOKIE, path="/api/auth")
    return response


@router.post("/api/auth/device/start", dependencies=[Depends(limit_auth)])
def device_start():
    if not google_device_enabled():
        raise HTTPException(status_code=503, detail="Google device sign-in is not configured")
    status, payload = google_post(
        GOOGLE_DEVICE_CODE, {"client_id": GOOGLE_DEVICE_CLIENT_ID, "scope": "openid email profile"}
    )
    if status != 200 or "device_code" not in payload:
        raise HTTPException(status_code=502, detail="Google device sign-in could not start")
    login_id = secrets.token_urlsafe(24)
    interval = int(payload.get("interval", 5))
    with _pending_lock:
        prune_pending()
        _device_logins[login_id] = {
            "device_code": payload["device_code"],
            "interval": interval,
            "next_poll": 0.0,
            "expires": time.monotonic() + int(payload.get("expires_in", 1800)),
        }
    return {
        "loginId": login_id,
        "userCode": payload["user_code"],
        "verificationUrl": payload.get("verification_url") or payload.get("verification_uri"),
        "interval": interval,
        "expiresIn": int(payload.get("expires_in", 1800)),
    }


class DevicePoll(BaseModel):
    model_config = ConfigDict(extra="forbid")
    loginId: str = Field(min_length=10, max_length=100)


@router.post("/api/auth/device/poll", dependencies=[Depends(limit_device_poll)])
def device_poll(payload: DevicePoll, request: Request):
    with _pending_lock:
        prune_pending()
        pending = _device_logins.get(payload.loginId)
        if pending is None:
            raise HTTPException(status_code=410, detail="Sign-in code expired")
        if time.monotonic() < pending["next_poll"]:
            return JSONResponse({"status": "pending"}, status_code=202)
        pending["next_poll"] = time.monotonic() + pending["interval"]
        device_code = pending["device_code"]
    status, tokens = google_post(
        GOOGLE_TOKEN,
        {
            "client_id": GOOGLE_DEVICE_CLIENT_ID,
            "client_secret": GOOGLE_DEVICE_CLIENT_SECRET,
            "device_code": device_code,
            "grant_type": DEVICE_GRANT,
        },
    )
    if status != 200 or "access_token" not in tokens:
        reason = tokens.get("error", "")
        if reason in ("authorization_pending", "slow_down"):
            if reason == "slow_down":
                with _pending_lock:
                    if payload.loginId in _device_logins:
                        _device_logins[payload.loginId]["interval"] += 5
            return JSONResponse({"status": "pending"}, status_code=202)
        with _pending_lock:
            _device_logins.pop(payload.loginId, None)
        detail = "Sign-in was declined" if reason == "access_denied" else "Sign-in code expired"
        raise HTTPException(status_code=410, detail=detail)
    with _pending_lock:
        _device_logins.pop(payload.loginId, None)
    profile = google_profile(tokens["access_token"])
    token, user = sign_in(profile["email"], profile.get("name", ""), profile.get("picture", ""))
    response = JSONResponse({"status": "signed-in", "user": user})
    set_session_cookie(response, token, is_secure(request))
    return response


class DevLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(default="", max_length=120)
    role: Role = "student"

    @field_validator("email")
    @classmethod
    def plausible_email(cls, value: str) -> str:
        value = value.strip().lower()
        local, _, domain = value.partition("@")
        if not local or "." not in domain or " " in value:
            raise ValueError("Enter an email address")
        return value


@router.post("/api/auth/dev-login", dependencies=[Depends(limit_auth)])
def dev_login(payload: DevLogin, request: Request):
    if not AUTH_DEV_LOGIN:
        raise HTTPException(status_code=404, detail="404 page not found")
    token, user = sign_in(payload.email, payload.name or payload.email.split("@")[0], "", payload.role)
    response = JSONResponse({"status": "signed-in", "user": user})
    set_session_cookie(response, token, is_secure(request))
    return response


@router.post("/api/auth/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        with connection() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))
    response = JSONResponse({"status": "signed-out"})
    response.delete_cookie(COOKIE, path="/")
    return response


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    role: Role

    @field_validator("email")
    @classmethod
    def plausible_email(cls, value: str) -> str:
        return DevLogin.plausible_email(value)


@router.get("/api/admin/users")
def list_users(_: dict = Depends(require_admin)):
    with connection() as db:
        rows = db.execute(
            """SELECT email, name, picture, role, last_login_at FROM users
               ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'staff' THEN 1 ELSE 2 END, email"""
        ).fetchall()
    return {
        "users": [{**user_payload(row), "lastLoginAt": row["last_login_at"]} for row in rows],
        "bootstrapAdmins": sorted(ADMIN_EMAILS),
    }


@router.post("/api/admin/users", dependencies=[Depends(limit_admin_write)])
def update_user_role(payload: RoleUpdate, admin: dict = Depends(require_admin)):
    if payload.email == admin["email"] and payload.role != "admin":
        raise HTTPException(status_code=409, detail="You cannot remove your own admin role")
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT role FROM users WHERE email = ?", (payload.email,)).fetchone()
        if current and current["role"] == "admin" and payload.role != "admin":
            admins = db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
            if admins <= 1:
                raise HTTPException(status_code=409, detail="Keep at least one admin")
        db.execute(
            """INSERT INTO users(email, role, created_at) VALUES (?, ?, ?)
               ON CONFLICT(email) DO UPDATE SET role = excluded.role""",
            (payload.email, payload.role, utc_now()),
        )
        row = db.execute("SELECT email, name, picture, role FROM users WHERE email = ?", (payload.email,)).fetchone()
    return {"user": user_payload(row)}
