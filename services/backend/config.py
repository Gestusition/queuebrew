import os
import re
from urllib.parse import urlparse

from fastapi import HTTPException

SQLITE_PATH = os.getenv("SQLITE_PATH", "/data/queuebrew.sqlite3")
PUSHOVER_APP_TOKEN = os.getenv("PUSHOVER_APP_TOKEN", "")
PUSHOVER_USER_KEY = os.getenv("PUSHOVER_USER_KEY", "")
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "admin@queuebrew.local")
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")
APP_ENV = os.getenv("APP_ENV", "development")
DATA_MODE = os.getenv("QUEUEBREW_MODE", "live").strip().lower() or "live"
if DATA_MODE not in ("live", "simulation"):
    raise RuntimeError("QUEUEBREW_MODE must be live or simulation")


def env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    value = int(raw)
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}")
    return value


def env_list(name: str, default: str = "") -> list[str]:
    # Compose passes unset variables as empty strings, so an empty value also means "use the default".
    return [item.strip() for item in (os.getenv(name) or default).split(",") if item.strip()]


def env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    return default if not raw else raw in ("1", "true", "yes", "on")


GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_DEVICE_CLIENT_ID = os.getenv("GOOGLE_DEVICE_CLIENT_ID", "").strip()
GOOGLE_DEVICE_CLIENT_SECRET = os.getenv("GOOGLE_DEVICE_CLIENT_SECRET", "").strip()
ADMIN_EMAILS = {email.lower() for email in env_list("ADMIN_EMAILS")}
ALLOWED_EMAIL_DOMAINS = {domain.lower().lstrip("@") for domain in env_list("ALLOWED_EMAIL_DOMAINS")}
# Email sign-in without Google, for automated tests only. Off unless explicitly enabled.
AUTH_DEV_LOGIN = env_flag("AUTH_DEV_LOGIN", False)
SENSOR_TOKEN = os.getenv("SENSOR_TOKEN", "").strip()
# Browser origins allowed to start the Google redirect flow (Google rejects LAN IP redirect URIs).
PUBLIC_ORIGINS = env_list(
    "PUBLIC_ORIGINS",
    ",".join(f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (3000, 3001, 3002)),
)

RETRAIN_INTERVAL_SECONDS = env_int("RETRAIN_INTERVAL_SECONDS", 60, 5, 86400)
MIN_TRAINING_SAMPLES = env_int("MIN_TRAINING_SAMPLES", 10, 2, 100000)
MIN_SERVICE_SAMPLES = env_int("MIN_SERVICE_SAMPLES", 10, 1, 100000)
BOOSTING_MIN_SAMPLES = env_int("BOOSTING_MIN_SAMPLES", 80, 10, 1000000)
HISTORY_DAYS = env_int("HISTORY_DAYS", 30, 1, 3650)
MAX_OCCUPANCY = env_int("MAX_OCCUPANCY", 1000, 1, 100000)
# Largest group staff can record with one "Payment done" press (the database allows up to 50).
MAX_PARTY_SIZE = env_int("MAX_PARTY_SIZE", 10, 1, 50)
ALERT_COOLDOWN_MINUTES = env_int("ALERT_COOLDOWN_MINUTES", 30, 0, 1440)
SESSION_DAYS = env_int("SESSION_DAYS", 7, 1, 90)
# Per-minute request limits for sign-in and user actions; see ratelimit.py for the scopes.
RATE_LIMIT_ENABLED = env_flag("RATE_LIMIT_ENABLED", True)
TICKET_ID = re.compile(r"[0-9a-fA-F-]{36}\Z")


def checked_ticket_id(ticket_id: str) -> str:
    if not TICKET_ID.fullmatch(ticket_id):
        raise HTTPException(status_code=404, detail="404 page not found")
    return ticket_id


def validate_runtime_config() -> None:
    if APP_ENV != "production":
        return
    required = {
        "SQLITE_PATH": SQLITE_PATH,
        "PUSHOVER_APP_TOKEN": PUSHOVER_APP_TOKEN,
        "PUSHOVER_USER_KEY": PUSHOVER_USER_KEY,
        "VAPID_PUBLIC_KEY": VAPID_PUBLIC_KEY,
        "VAPID_PRIVATE_KEY": VAPID_PRIVATE_KEY,
        "VAPID_SUBJECT": VAPID_SUBJECT,
        "FRONTEND_ORIGIN": FRONTEND_ORIGIN,
    }
    required["ADMIN_EMAILS"] = ",".join(sorted(ADMIN_EMAILS))
    required["SENSOR_TOKEN"] = SENSOR_TOKEN
    for name, value in required.items():
        if not value.strip() or value.startswith("replace-"):
            raise RuntimeError(f"{name} requires a production value")
    subject = VAPID_SUBJECT
    if subject.endswith(("@example.com", ".local")):
        raise RuntimeError("VAPID_SUBJECT must be a real contact")
    if not (subject.startswith("https://") or ("@" in subject and ":" not in subject)):
        raise RuntimeError("VAPID_SUBJECT must be an email address or HTTPS URL")
    if AUTH_DEV_LOGIN:
        raise RuntimeError("AUTH_DEV_LOGIN must be off in production")
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET) and not (
        GOOGLE_DEVICE_CLIENT_ID and GOOGLE_DEVICE_CLIENT_SECRET
    ):
        raise RuntimeError("Production requires a Google OAuth client")
    if len(SENSOR_TOKEN) < 24:
        raise RuntimeError("SENSOR_TOKEN must be at least 24 characters in production")
    origin = urlparse(FRONTEND_ORIGIN)
    if origin.scheme != "https" or not origin.netloc:
        raise RuntimeError("FRONTEND_ORIGIN must use HTTPS in production")
