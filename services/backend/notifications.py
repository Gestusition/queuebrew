import ipaddress
import json
import logging
import threading
import time
import urllib.parse
import urllib.request

from auth import require_user
from config import (
    ALERT_COOLDOWN_MINUTES,
    PUSHOVER_APP_TOKEN,
    PUSHOVER_USER_KEY,
    VAPID_PRIVATE_KEY,
    VAPID_PUBLIC_KEY,
    VAPID_SUBJECT,
    checked_ticket_id,
)
from database import connection, utc_now
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pywebpush import WebPushException, webpush
from ratelimit import TICKET_WRITE, by_user

router = APIRouter()
limit_ticket_write = by_user(TICKET_WRITE, require_user)
_alert_lock = threading.Lock()
_last_alert = 0.0


def send_pushover(occupancy: int) -> None:
    global _last_alert
    if not PUSHOVER_APP_TOKEN or not PUSHOVER_USER_KEY:
        return
    with _alert_lock:
        if _last_alert and time.monotonic() - _last_alert < ALERT_COOLDOWN_MINUTES * 60:
            return
        _last_alert = time.monotonic()
    body = urllib.parse.urlencode(
        {
            "token": PUSHOVER_APP_TOKEN,
            "user": PUSHOVER_USER_KEY,
            "title": "QueueBrew high demand",
            "message": f"Current occupancy is {occupancy}. Review the staffing recommendation.",
        }
    ).encode("utf-8")
    try:
        request = urllib.request.Request("https://api.pushover.net/1/messages.json", data=body, method="POST")
        with urllib.request.urlopen(request, timeout=4) as response:
            if response.status != 200:
                logging.warning("Pushover returned HTTP %s", response.status)
    except Exception as error:
        logging.warning("Pushover notification failed: %s", error)


def valid_push_endpoint(endpoint: str) -> bool:
    if len(endpoint) > 2048:
        return False
    try:
        parsed = urllib.parse.urlparse(endpoint)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username
        or parsed.password
        or parsed.fragment
        or port not in (None, 443)
    ):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return host in {
        "fcm.googleapis.com",
        "updates.push.services.mozilla.com",
        "web.push.apple.com",
    } or host.endswith(".notify.windows.com")


class SubscriptionKeys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(min_length=40, max_length=200)
    auth: str = Field(min_length=16, max_length=100)


class SubscriptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(max_length=2048)
    # PushSubscription.toJSON() always includes expirationTime (usually null).
    expirationTime: float | None = None
    keys: SubscriptionKeys


@router.get("/api/push/config")
def push_config():
    return {
        "enabled": bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY),
        "publicKey": VAPID_PUBLIC_KEY,
    }


@router.post("/api/tickets/{ticket_id}/subscription", dependencies=[Depends(limit_ticket_write)])
def save_subscription(ticket_id: str, payload: SubscriptionInput, user: dict = Depends(require_user)):
    if not VAPID_PUBLIC_KEY or not VAPID_PRIVATE_KEY:
        raise HTTPException(status_code=503, detail="Push is not configured")
    ticket_id = checked_ticket_id(ticket_id)
    if not valid_push_endpoint(payload.endpoint):
        raise HTTPException(status_code=400, detail="Invalid push subscription")
    with connection() as db:
        owner = db.execute("SELECT user_email FROM tickets WHERE id = ?", (str(ticket_id),)).fetchone()
        if owner is None or owner["user_email"] != user["email"]:
            raise HTTPException(status_code=404, detail="Ticket not found")
        db.execute(
            """INSERT INTO push_subscriptions
               (ticket_id, endpoint, p256dh, auth, created_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(endpoint) DO UPDATE SET
                 ticket_id = excluded.ticket_id,
                 p256dh = excluded.p256dh,
                 auth = excluded.auth""",
            (
                str(ticket_id),
                payload.endpoint,
                payload.keys.p256dh,
                payload.keys.auth,
                utc_now(),
            ),
        )
    return JSONResponse({"subscribed": True}, status_code=201)


def notify_ticket_turn(ticket_id: str, number: int) -> None:
    if not VAPID_PUBLIC_KEY or not VAPID_PRIVATE_KEY:
        return
    with connection() as db:
        rows = db.execute(
            "SELECT endpoint, p256dh, auth FROM push_subscriptions WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchall()
    subject = VAPID_SUBJECT if VAPID_SUBJECT.startswith("https://") else f"mailto:{VAPID_SUBJECT}"
    payload = json.dumps(
        {
            "title": "QueueBrew",
            "body": f"Ticket #{number} is now called.",
            "url": f"/ticket?id={ticket_id}",
        }
    )
    for row in rows:
        try:
            webpush(
                subscription_info={
                    "endpoint": row["endpoint"],
                    "keys": {"p256dh": row["p256dh"], "auth": row["auth"]},
                },
                data=payload,
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims={"sub": subject},
                ttl=300,
                timeout=4,
            )
        except WebPushException as error:
            response = getattr(error, "response", None)
            if response is not None and response.status_code in (404, 410):
                with connection() as db:
                    db.execute(
                        "DELETE FROM push_subscriptions WHERE endpoint = ?",
                        (row["endpoint"],),
                    )
            else:
                logging.warning("Ticket push failed: %s", error)
        except Exception as error:
            logging.warning("Ticket push failed: %s", error)
