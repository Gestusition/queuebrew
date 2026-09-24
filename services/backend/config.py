import hmac
import os
import re
from urllib.parse import urlparse

from fastapi import HTTPException, Request

SQLITE_PATH = os.getenv("SQLITE_PATH", "/data/queuebrew.sqlite3")
SENSOR_API_KEY = os.getenv("SENSOR_API_KEY", "")
STAFF_API_KEY = os.getenv("STAFF_API_KEY", "")
PUSHOVER_APP_TOKEN = os.getenv("PUSHOVER_APP_TOKEN", "")
PUSHOVER_USER_KEY = os.getenv("PUSHOVER_USER_KEY", "")
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "admin@queuebrew.local")
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")
TICKET_ID = re.compile(r"[0-9a-fA-F-]{36}\Z")


def checked_ticket_id(ticket_id: str) -> str:
    if not TICKET_ID.fullmatch(ticket_id):
        raise HTTPException(status_code=404, detail="404 page not found")
    return ticket_id


def validate_runtime_config() -> None:
    if os.getenv("APP_ENV", "development") != "production":
        return
    required = {
        "SQLITE_PATH": SQLITE_PATH,
        "SENSOR_API_KEY": SENSOR_API_KEY,
        "STAFF_API_KEY": STAFF_API_KEY,
        "PUSHOVER_APP_TOKEN": PUSHOVER_APP_TOKEN,
        "PUSHOVER_USER_KEY": PUSHOVER_USER_KEY,
        "VAPID_PUBLIC_KEY": VAPID_PUBLIC_KEY,
        "VAPID_PRIVATE_KEY": VAPID_PRIVATE_KEY,
        "VAPID_SUBJECT": VAPID_SUBJECT,
        "FRONTEND_ORIGIN": FRONTEND_ORIGIN,
    }
    for name, value in required.items():
        if not value.strip() or value.startswith("replace-"):
            raise RuntimeError(f"{name} requires a production value")
    for name, value in (("SENSOR_API_KEY", SENSOR_API_KEY), ("STAFF_API_KEY", STAFF_API_KEY)):
        if len(value) < 32 or "queuebrew-local" in value:
            raise RuntimeError(f"{name} must be a unique secret with at least 32 characters")
    if SENSOR_API_KEY == STAFF_API_KEY:
        raise RuntimeError("SENSOR_API_KEY and STAFF_API_KEY must differ")
    subject = VAPID_SUBJECT
    if subject.endswith("@example.com") or subject.endswith(".local"):
        raise RuntimeError("VAPID_SUBJECT must be a real contact")
    if not (subject.startswith("https://") or ("@" in subject and ":" not in subject)):
        raise RuntimeError("VAPID_SUBJECT must be an email address or HTTPS URL")
    origin = urlparse(FRONTEND_ORIGIN)
    if origin.scheme != "https" or not origin.netloc:
        raise RuntimeError("FRONTEND_ORIGIN must use HTTPS in production")


def require_key(request: Request, name: str) -> None:
    expected = SENSOR_API_KEY if name == "sensor" else STAFF_API_KEY
    if not expected:
        raise HTTPException(status_code=503, detail="API key is not configured")
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer ") or not hmac.compare_digest(auth[7:], expected):
        raise HTTPException(status_code=401, detail="Unauthorized")
