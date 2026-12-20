"""Opt-in, session-scoped browser push for live long-wait episodes."""

import asyncio
import base64
import binascii
import json
import logging
from datetime import UTC, datetime, time, timedelta
from urllib.parse import urlsplit

import clock
import datamode
from auth import COOKIE, require_staff, require_user, token_hash
from cafeteria import get_profile
from config import (
    PUSH_COOLDOWN_MINUTES,
    PUSH_POLL_SECONDS,
    VAPID_PRIVATE_KEY,
    VAPID_PUBLIC_KEY,
    VAPID_SUBJECT,
)
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from database import connection
from fastapi import APIRouter, Depends, HTTPException, Request
from model import estimate_now
from observations import limit_heavy_read
from py_vapid import Vapid, VapidException
from pydantic import BaseModel, ConfigDict, Field
from pywebpush import WebPushException, webpush
from ratelimit import STAFF_WRITE, by_user
from requests import Session

router = APIRouter(prefix="/api/push", dependencies=[Depends(require_staff)])
limit_push_write = by_user(STAFF_WRITE, require_user)
log = logging.getLogger(__name__)
PUSH_PAYLOAD = json.dumps(
    {"title": "QueueBrew", "body": "The estimated cafeteria wait reached the staff alert threshold."}
)
URLSAFE = r"^[A-Za-z0-9_-]+$"


def configured() -> bool:
    if not any((VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_SUBJECT)):
        return False
    if not all((VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_SUBJECT)):
        raise RuntimeError("Set all three VAPID variables to enable Web Push.")
    subject = urlsplit(VAPID_SUBJECT)
    if not ((subject.scheme == "mailto" and "@" in subject.path) or (subject.scheme == "https" and subject.hostname)):
        raise RuntimeError("VAPID_SUBJECT needs a mailto: or HTTPS contact.")
    try:
        key = Vapid.from_string(VAPID_PRIVATE_KEY)
        public = key.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        if decode_key(VAPID_PUBLIC_KEY) != public:
            raise ValueError("Key mismatch")
    except (ValueError, TypeError, VapidException):
        raise RuntimeError("Configure a matching VAPID key pair.") from None
    return True


def decode_key(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def valid_push_endpoint(endpoint: str) -> bool:
    if "\\" in endpoint or any(character.isspace() or ord(character) < 32 for character in endpoint):
        return False
    try:
        parsed = urlsplit(endpoint)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        return False
    allowed_host = host in {
        "fcm.googleapis.com",
        "updates.push.services.mozilla.com",
        "web.push.apple.com",
    } or host.endswith(".notify.windows.com")
    return (
        parsed.scheme == "https"
        and allowed_host
        and port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
        and bool(parsed.path and parsed.path != "/")
    )


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(min_length=1, max_length=2048)


class SubscriptionKeys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(min_length=87, max_length=87, pattern=URLSAFE)
    auth: str = Field(min_length=22, max_length=22, pattern=URLSAFE)


class Subscription(Endpoint):
    expirationTime: float | None = Field(default=None, gt=0, le=100_000_000_000_000, allow_inf_nan=False)
    keys: SubscriptionKeys


def subscriber(request: Request) -> str:
    # This router has already authenticated the staff session.
    return token_hash(request.cookies[COOKIE])


@router.get("/config")
def push_config():
    enabled = bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY and VAPID_SUBJECT)
    return {"enabled": enabled, "publicKey": VAPID_PUBLIC_KEY if enabled else ""}


@router.post("/status", dependencies=[Depends(limit_heavy_read)])
def status(payload: Endpoint, session: str = Depends(subscriber)):
    with connection() as db:
        active = db.execute(
            """SELECT 1 FROM web_push_subscriptions WHERE endpoint = ? AND session_token_hash = ?
               AND application_server_key = ? AND (expires_at IS NULL OR expires_at > ?)""",
            (payload.endpoint, session, VAPID_PUBLIC_KEY, clock.iso(clock.real_now())),
        ).fetchone()
    return {"subscribed": active is not None}


@router.post("/subscription", dependencies=[Depends(limit_push_write)])
def subscribe(payload: Subscription, session: str = Depends(subscriber)):
    if not (VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY and VAPID_SUBJECT):
        raise HTTPException(503, "Browser notifications are not configured.")
    if not valid_push_endpoint(payload.endpoint):
        raise HTTPException(400, "This browser push service is unsupported.")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode_key(payload.keys.p256dh))
        if len(decode_key(payload.keys.auth)) != 16:
            raise ValueError("Invalid subscription auth")
    except (ValueError, binascii.Error) as error:
        raise HTTPException(400, "Invalid browser push subscription.") from error
    expires = datetime.fromtimestamp(payload.expirationTime / 1000, UTC) if payload.expirationTime else None
    if expires is not None and expires <= clock.real_now():
        raise HTTPException(400, "This browser push subscription has expired.")
    with connection() as db:
        saved = db.execute(
            """INSERT INTO web_push_subscriptions
               (endpoint, session_token_hash, p256dh, auth, expires_at, application_server_key)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(endpoint) DO UPDATE SET
                   session_token_hash = excluded.session_token_hash, expires_at = excluded.expires_at,
                   application_server_key = excluded.application_server_key
               WHERE web_push_subscriptions.p256dh = excluded.p256dh AND web_push_subscriptions.auth = excluded.auth
               RETURNING endpoint""",
            (
                payload.endpoint,
                session,
                payload.keys.p256dh,
                payload.keys.auth,
                clock.iso(expires) if expires else None,
                VAPID_PUBLIC_KEY,
            ),
        ).fetchone()
        if saved is None:
            raise HTTPException(409, "Renew this browser push subscription and try again.")
    return {"subscribed": True}


@router.post("/unsubscribe", dependencies=[Depends(limit_push_write)])
def unsubscribe(payload: Endpoint, session: str = Depends(subscriber)):
    with connection() as db:
        db.execute(
            "DELETE FROM web_push_subscriptions WHERE endpoint = ? AND session_token_hash = ?",
            (payload.endpoint, session),
        )
    return {"subscribed": False}


class PushSession(Session):
    def request(self, method, url, **kwargs):
        # Never follow a push endpoint redirect to another destination.
        return super().request(method, url, **{**kwargs, "allow_redirects": False})


def send_to_browser(transport: PushSession, row) -> None:
    if not valid_push_endpoint(row["endpoint"]):
        return
    try:
        response = webpush(
            subscription_info={"endpoint": row["endpoint"], "keys": {"p256dh": row["p256dh"], "auth": row["auth"]}},
            data=PUSH_PAYLOAD,
            vapid_private_key=VAPID_PRIVATE_KEY,
            vapid_claims={"sub": VAPID_SUBJECT},
            ttl=120,
            timeout=4,
            requests_session=transport,
        )
        if response.status_code >= 300:
            log.warning("The browser push provider did not accept the alert.")
    except WebPushException as error:
        if error.response is not None and error.response.status_code in (404, 410):
            with connection() as db:
                db.execute(
                    """DELETE FROM web_push_subscriptions WHERE endpoint = ? AND session_token_hash = ?
                       AND application_server_key = ?""",
                    (row["endpoint"], row["session_token_hash"], VAPID_PUBLIC_KEY),
                )
        else:
            log.warning("The browser push provider did not accept the alert.")
    except Exception:
        log.warning("Browser push delivery failed.")


def eligible_subscriptions(db, now: datetime):
    at = clock.iso(now)
    return db.execute(
        """SELECT p.endpoint, p.session_token_hash, p.p256dh, p.auth FROM web_push_subscriptions p
           JOIN sessions s ON s.token_hash = p.session_token_hash JOIN users u ON u.email = s.email
           WHERE s.expires_at > ? AND u.role IN ('staff', 'admin') AND p.application_server_key = ?
                AND (p.expires_at IS NULL OR p.expires_at > ?)""",
        (at, VAPID_PUBLIC_KEY, at),
    ).fetchall()


def claim_alert(now: datetime, active: bool, opening: datetime):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        mode = db.execute("SELECT value FROM settings WHERE key = 'mode'").fetchone()
        if mode is not None and mode["value"] != "live":
            return []
        state = db.execute("SELECT active, last_sent_at FROM web_push_alert_state WHERE id = 1").fetchone()
        if not active:
            if state and state["active"]:
                db.execute("UPDATE web_push_alert_state SET active = 0 WHERE id = 1")
            return []
        if state and state["last_sent_at"]:
            sent = datetime.fromisoformat(state["last_sent_at"])
            if (state["active"] and sent >= opening) or now - sent < timedelta(minutes=PUSH_COOLDOWN_MINUTES):
                return []
        recipients = eligible_subscriptions(db, now)
        if recipients:
            db.execute(
                """INSERT INTO web_push_alert_state VALUES (1, 1, ?)
                   ON CONFLICT(id) DO UPDATE SET active = 1, last_sent_at = excluded.last_sent_at""",
                (clock.iso(now),),
            )
        return recipients


def check_wait_alert() -> None:
    if datamode.is_simulation():
        return
    now = clock.real_now()
    profile = get_profile()
    local = now.astimezone(profile.zone)
    opening = datetime.combine(local.date(), time.fromisoformat(profile.openTime), profile.zone)
    closing = datetime.combine(local.date(), time.fromisoformat(profile.closeTime), profile.zone)
    if not opening <= now < closing:
        claim_alert(now, False, opening)
        return
    with connection() as db:
        if not eligible_subscriptions(db, now):
            return
    estimated, context = estimate_now(now)
    if context["mode"] != "live" or datamode.is_simulation():
        return
    active = estimated["status"] == "ready" and estimated["entriesLast15"] > 0 and estimated["longWait"]
    recipients = claim_alert(now, active, opening)
    if recipients:
        with PushSession() as transport:
            for row in recipients:
                if datamode.is_simulation():
                    break
                with connection() as db:
                    current = db.execute(
                        """SELECT 1 FROM web_push_subscriptions p JOIN sessions s ON s.token_hash=p.session_token_hash
                           JOIN users u ON u.email=s.email WHERE p.endpoint=? AND p.session_token_hash=?
                           AND u.role IN ('staff', 'admin') AND s.expires_at > ? AND p.application_server_key = ?""",
                        (row["endpoint"], row["session_token_hash"], clock.iso(clock.real_now()), VAPID_PUBLIC_KEY),
                    ).fetchone()
                if current:
                    send_to_browser(transport, row)


async def run_alerts() -> None:
    while True:
        try:
            await asyncio.to_thread(check_wait_alert)
        except Exception:
            log.warning("Could not check the live browser push alert.")
        await asyncio.sleep(PUSH_POLL_SECONDS)
