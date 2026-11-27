"""In-memory sliding-window rate limits for sign-in and user actions.

Limits are kept per API process, which matches the single uvicorn worker in Compose. They are
deliberately not applied to the sensor bridge or the virtual circuit (`/api/observations`,
`/api/simulation/clock`, `/api/simulation/payments`): those already require the sensor token, and simulation mode can post
many events per second when the clock runs fast.

Sign-in routes have no user yet, so they are keyed by client address. Browsers reach FastAPI
through each app's `/api` proxy, so the direct peer is the Next.js server; when that peer is a
loopback or private address, the last `X-Forwarded-For` entry is used instead. That header can be
set by the client, so every sign-in scope also has a shared cap across all clients.
"""

import ipaddress
import math
import time
from collections import deque
from dataclasses import dataclass
from threading import Lock

from config import RATE_LIMIT_ENABLED, env_int
from fastapi import Depends, HTTPException, Request

WINDOW_SECONDS = 60.0
_lock = Lock()
_hits: dict[tuple[str, str], deque[float]] = {}
_last_sweep = 0.0


@dataclass(frozen=True)
class Limit:
    scope: str
    per_key: int
    shared: int = 0


def _limit(scope: str, env: str, default: int, shared_env: str = "", shared_default: int = 0) -> Limit:
    per_key = env_int(env, default, 1, 100000)
    shared = env_int(shared_env, shared_default, 1, 1000000) if shared_env else 0
    return Limit(scope, per_key, shared)


# Requests per minute. Sessions last days, so sign-in traffic is low even at the lunch peak, but a
# campus network may put many students behind one address, so per-address limits stay generous.
AUTH = _limit("auth", "RATE_LIMIT_AUTH_PER_MINUTE", 30, "RATE_LIMIT_AUTH_TOTAL_PER_MINUTE", 600)
# The device page polls every few seconds and the API already paces calls to Google per login.
DEVICE_POLL = _limit("device-poll", "RATE_LIMIT_DEVICE_POLL_PER_MINUTE", 120)
TICKET_WRITE = _limit("ticket-write", "RATE_LIMIT_TICKET_WRITES_PER_MINUTE", 20)
STAFF_WRITE = _limit("staff-write", "RATE_LIMIT_STAFF_WRITES_PER_MINUTE", 120)
ADMIN_WRITE = _limit("admin-write", "RATE_LIMIT_ADMIN_WRITES_PER_MINUTE", 60)
# Expensive reads (dashboard history, capacity plan, predictions, Arena export). Each open page
# polls every few seconds, so this allows several tabs per user.
HEAVY_READ = _limit("heavy-read", "RATE_LIMIT_READS_PER_MINUTE", 300)


def _trusted_proxy(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


def client_address(request: Request) -> str:
    peer = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded and _trusted_proxy(peer):
        candidate = forwarded.split(",")[-1].strip()
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            pass
    return peer or "unknown"


def _sweep(now: float) -> None:
    global _last_sweep
    if now - _last_sweep < WINDOW_SECONDS:
        return
    _last_sweep = now
    for key in [key for key, hits in _hits.items() if not hits or hits[-1] <= now - WINDOW_SECONDS]:
        del _hits[key]


def _retry_after(hits: deque[float], now: float) -> int:
    return max(1, math.ceil(hits[0] + WINDOW_SECONDS - now))


def hit(limit: Limit, key: str) -> None:
    """Count one request, or raise 429 when the key or the shared scope is over its limit."""
    if not RATE_LIMIT_ENABLED:
        return
    now = time.monotonic()
    buckets = [((limit.scope, key), limit.per_key)]
    if limit.shared:
        buckets.append(((limit.scope, "*"), limit.shared))
    with _lock:
        _sweep(now)
        windows = []
        for bucket, allowed in buckets:
            hits = _hits.setdefault(bucket, deque())
            while hits and hits[0] <= now - WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= allowed:
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Please wait a moment and try again.",
                    headers={"Retry-After": str(_retry_after(hits, now))},
                )
            windows.append(hits)
        for hits in windows:
            hits.append(now)


def reset() -> None:
    with _lock:
        _hits.clear()


def by_address(limit: Limit):
    def dependency(request: Request) -> None:
        hit(limit, client_address(request))

    return dependency


def by_user(limit: Limit, user_dependency):
    """Key by the signed-in user. Pass `auth.require_user`; FastAPI caches it per request, so a
    route that also depends on it (or on a role check built from it) looks the session up once."""

    def dependency(user: dict = Depends(user_dependency)) -> None:
        hit(limit, user["email"])

    return dependency


limit_auth = by_address(AUTH)
limit_device_poll = by_address(DEVICE_POLL)
