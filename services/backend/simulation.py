"""Virtual clock and controls for simulation mode.

In simulation mode the API owns a clock that runs at an adjustable speed. The virtual circuit
(hardware/bridge/virtual_circuit.py) reads it with the simulated day's shift plan, generates door
entries and register payments up to that time, and posts them. Dashboards, history, and
estimates then use simulated time.
"""

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from threading import Lock

import datamode
from auth import limit_admin_write, require_admin, require_sensor, require_staff
from cafeteria import WEEKDAYS, get_profile, minutes_of
from database import connection, utc_now
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from staffing import resolved_plan

router = APIRouter()
MIN_SPEED = 0.25
MAX_SPEED = 300.0
CIRCUIT_TIMEOUT_SECONDS = 5.0

_lock = Lock()
_state: dict | None = None


def enabled() -> bool:
    return datamode.is_simulation()


def next_service_start(after: datetime) -> datetime:
    """First opening time at or after `after` on a day with expected customers."""
    profile = get_profile()
    local = after.astimezone(profile.zone)
    for offset in range(8):
        day = (local + timedelta(days=offset)).date()
        if profile.dailyCustomers[WEEKDAYS[day.weekday()]] <= 0:
            continue
        midnight = datetime(day.year, day.month, day.day, tzinfo=profile.zone)
        opening = midnight + timedelta(minutes=minutes_of(profile.openTime))
        closing = midnight + timedelta(minutes=minutes_of(profile.closeTime))
        if offset == 0 and local >= closing:
            continue
        return max(opening, after.astimezone(profile.zone)) if offset == 0 else opening
    return after


def _initial_state() -> dict:
    with connection() as db:
        row = db.execute("SELECT value FROM settings WHERE key = 'simulation'").fetchone()
    saved = json.loads(row["value"]) if row else {}
    clock = datetime.fromisoformat(saved["clock"]) if saved.get("clock") else None
    if clock is None:
        today = datetime.now(UTC).astimezone(get_profile().zone)
        clock = next_service_start(today.replace(hour=0, minute=0, second=0, microsecond=0))
    return {
        "anchor_clock": clock.astimezone(UTC),
        "anchor_real": time.monotonic(),
        "speed": min(MAX_SPEED, max(MIN_SPEED, float(saved.get("speed", 10.0)))),
        "paused": bool(saved.get("paused", False)),
        "epoch": int(saved.get("epoch", 0)),
        "circuit_seen": 0.0,
    }


def _state_locked() -> dict:
    global _state
    if _state is None:
        _state = _initial_state()
    return _state


def _clock_of(state: dict) -> datetime:
    if state["paused"]:
        return state["anchor_clock"]
    elapsed = time.monotonic() - state["anchor_real"]
    return state["anchor_clock"] + timedelta(seconds=elapsed * state["speed"])


def _reanchor(state: dict, clock: datetime) -> None:
    state["anchor_clock"] = clock
    state["anchor_real"] = time.monotonic()


def _persist(state: dict) -> None:
    value = json.dumps(
        {
            "clock": _clock_of(state).isoformat(),
            "speed": state["speed"],
            "paused": state["paused"],
            "epoch": state["epoch"],
        }
    )
    with connection() as db:
        db.execute(
            """INSERT INTO settings(key, value, updated_at) VALUES ('simulation', ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
            (value, utc_now()),
        )


def persist_now() -> None:
    with _lock:
        _persist(_state_locked())


def clock_and_epoch() -> tuple[datetime, int]:
    with _lock:
        state = _state_locked()
        return _clock_of(state), state["epoch"]


def now() -> datetime:
    with _lock:
        return _clock_of(_state_locked())


def roll_over_if_closed() -> None:
    """Jump to the next service day once the simulated cafeteria has closed."""
    if not enabled():
        return
    profile = get_profile()
    with _lock:
        state = _state_locked()
        clock = _clock_of(state)
        local = clock.astimezone(profile.zone)
        closing = local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
            minutes=minutes_of(profile.closeTime)
        )
        if local < closing:
            return
        _reanchor(state, next_service_start(closing + timedelta(seconds=1)).astimezone(UTC))
        state["epoch"] += 1
        _persist(state)


async def run_clock() -> None:
    ticks = 0
    while True:
        await asyncio.sleep(1)
        try:
            await asyncio.to_thread(roll_over_if_closed)
            ticks += 1
            if ticks % 10 == 0 and enabled():
                await asyncio.to_thread(persist_now)
        except Exception as error:
            print(f"Simulation clock update failed: {error}", flush=True)


def status_payload(state: dict) -> dict:
    profile = get_profile()
    clock = _clock_of(state)
    return {
        "enabled": True,
        "clock": clock.isoformat().replace("+00:00", "Z"),
        "localClock": clock.astimezone(profile.zone).isoformat(),
        "speed": state["speed"],
        "paused": state["paused"],
        "epoch": state["epoch"],
        "minSpeed": MIN_SPEED,
        "maxSpeed": MAX_SPEED,
        "circuitConnected": time.monotonic() - state["circuit_seen"] < CIRCUIT_TIMEOUT_SECONDS,
    }


def require_enabled() -> None:
    if not enabled():
        raise HTTPException(status_code=409, detail="Simulation mode is off. Turn it on in Admin settings.")


@router.get("/api/simulation", dependencies=[Depends(require_staff)])
def simulation_status():
    if not enabled():
        return {"enabled": False}
    with _lock:
        return status_payload(_state_locked())


class SimulationControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    speed: float | None = Field(default=None, ge=MIN_SPEED, le=MAX_SPEED)
    paused: bool | None = None
    action: str | None = Field(default=None, pattern="^(next-day|restart-day)$")


@router.post("/api/simulation", dependencies=[Depends(limit_admin_write)])
def control_simulation(payload: SimulationControl, admin: dict = Depends(require_admin)):
    if payload.enabled is not None and payload.enabled != enabled():
        datamode.set_mode("simulation" if payload.enabled else "live", admin["email"])
    if not enabled():
        if payload.speed is not None or payload.paused is not None or payload.action:
            require_enabled()
        return {"enabled": False}
    profile = get_profile()
    with _lock:
        state = _state_locked()
        clock = _clock_of(state)
        _reanchor(state, clock)
        if payload.speed is not None:
            state["speed"] = payload.speed
        if payload.paused is not None:
            state["paused"] = payload.paused
        if payload.action:
            local = clock.astimezone(profile.zone)
            midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
            target = midnight + timedelta(days=1) if payload.action == "next-day" else midnight
            _reanchor(state, next_service_start(target).astimezone(UTC))
            state["epoch"] += 1
        _persist(state)
        return status_payload(state)


@router.get("/api/simulation/clock", dependencies=[Depends(require_sensor), Depends(require_enabled)])
def circuit_clock():
    with _lock:
        state = _state_locked()
        state["circuit_seen"] = time.monotonic()
        payload = status_payload(state)
    # The circuit staffs its stations from the simulated day's shift plan.
    day = datetime.fromisoformat(payload["localClock"]).date()
    payload["shiftPlan"] = resolved_plan("simulation", day)[0]
    return payload
