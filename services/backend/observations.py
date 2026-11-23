from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

import clock
import datamode
from auth import require_sensor, require_user
from cafeteria import get_profile
from config import HISTORY_DAYS, MAX_OCCUPANCY, PUSHOVER_APP_TOKEN, PUSHOVER_USER_KEY
from database import as_utc, connection
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse
from model import prediction
from notifications import send_pushover
from pydantic import BaseModel, ConfigDict, Field, model_validator
from ratelimit import HEAVY_READ, by_user

router = APIRouter()
limit_heavy_read = by_user(HEAVY_READ, require_user)


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrivals: int = Field(default=0, ge=0, le=MAX_OCCUPANCY, strict=True)
    departures: int = Field(default=0, ge=0, le=MAX_OCCUPANCY, strict=True)
    observedWaitMinutes: float | None = Field(default=None, ge=0, le=180)
    serviceSeconds: float | None = Field(default=None, gt=0, le=3600)
    menuCategory: str = ""
    eventId: UUID | None = None
    # The virtual circuit posts as "simulation" and stamps crossings with simulated time.
    source: Literal["sensor", "simulation"] = "sensor"
    recordedAt: datetime | None = None

    @model_validator(mode="after")
    def valid_measurement(self):
        if self.source == "simulation" and not datamode.is_simulation():
            raise ValueError("Simulation mode is off")
        if self.recordedAt is not None:
            if self.source != "simulation":
                raise ValueError("recordedAt is accepted only from the virtual circuit")
            if self.recordedAt.tzinfo is None:
                raise ValueError("recordedAt needs a time zone")
            now = clock.now()
            if not now - timedelta(days=1) <= self.recordedAt <= now + timedelta(minutes=1):
                raise ValueError("recordedAt is outside the simulated day")
        if self.menuCategory and self.menuCategory not in get_profile().menuCategories:
            raise ValueError("Invalid menu category")
        if (
            self.arrivals == 0
            and self.departures == 0
            and self.observedWaitMinutes is None
            and self.serviceSeconds is None
        ):
            raise ValueError("Empty observation")
        return self


def local_day_start(now: datetime) -> str:
    local = now.astimezone(get_profile().zone)
    return clock.iso(local.replace(hour=0, minute=0, second=0, microsecond=0))


def current_occupancy(db, now: datetime | None = None, source: str | None = None) -> int:
    """People in line now. The count restarts each local day so sensor drift does not carry over."""
    latest = db.execute(
        """SELECT occupancy FROM observations
           WHERE source = ? AND recorded_at >= ?
           ORDER BY recorded_at DESC, id DESC LIMIT 1""",
        (source or datamode.observation_source(), local_day_start(now or clock.now())),
    ).fetchone()
    return int(latest[0]) if latest else 0


@router.get("/api/dashboard", dependencies=[Depends(limit_heavy_read)])
def dashboard(_: dict = Depends(require_user)):
    profile = get_profile()
    local_time = profile.zone
    now = clock.now()
    source = datamode.observation_source()
    with connection() as db:
        latest = db.execute(
            """SELECT occupancy, arrivals, departures, recorded_at, source
               FROM observations WHERE source = ?
               ORDER BY recorded_at DESC, id DESC LIMIT 1""",
            (source,),
        ).fetchone()
        waiting_tickets = db.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = 'waiting' AND mode = ?", (datamode.current_mode(),)
        ).fetchone()[0]
        result = {
            "occupancy": current_occupancy(db, now, source) if latest else 0,
            "arrivals": int(latest["arrivals"]) if latest else 0,
            "departures": int(latest["departures"]) if latest else 0,
            "todayArrivals": 0,
            "recordedAt": as_utc(latest["recorded_at"]) if latest else None,
            "dataSource": latest["source"] if latest else "",
            "hasData": latest is not None,
            "waitingTickets": waiting_tickets,
            "prediction": None,
            "trend": [],
            "heatmap": [],
            "notificationsEnabled": bool(PUSHOVER_APP_TOKEN and PUSHOVER_USER_KEY),
            "alertThreshold": profile.occupancyAlertThreshold,
            "now": clock.iso(now),
        }
        if latest:
            start_local = now.astimezone(local_time).replace(hour=0, minute=0, second=0, microsecond=0)
            start_utc = clock.iso(start_local)
            end_utc = clock.iso(start_local + timedelta(days=1))
            today_rows = db.execute(
                """SELECT recorded_at, arrivals, occupancy FROM observations
                   WHERE source = ? AND recorded_at >= ? AND recorded_at < ?
                   ORDER BY recorded_at DESC, id DESC""",
                (source, start_utc, end_utc),
            ).fetchall()
            result["todayArrivals"] = sum(int(row["arrivals"]) for row in today_rows)
            result["trend"] = [
                {
                    "label": datetime.fromisoformat(row["recorded_at"]).astimezone(local_time).strftime("%H:%M"),
                    "occupancy": int(row["occupancy"]),
                }
                for row in reversed(today_rows[:12])
            ]
            cutoff = clock.iso(now - timedelta(days=HISTORY_DAYS + 1))
            heat_rows = db.execute(
                """SELECT recorded_at, occupancy FROM observations
                   WHERE source = ? AND recorded_at >= ?""",
                (source, cutoff),
            ).fetchall()
            buckets: dict[tuple[str, int], list[int]] = defaultdict(list)
            for row in heat_rows:
                local = datetime.fromisoformat(row["recorded_at"]).astimezone(local_time)
                buckets[(local.date().isoformat(), local.hour)].append(int(row["occupancy"]))
            result["heatmap"] = [
                {
                    "day": day,
                    "hour": hour,
                    "occupancy": int(sum(values) / len(values) + 0.5),
                }
                for (day, hour), values in sorted(buckets.items())
            ]
    if latest:
        result["prediction"] = prediction(result["occupancy"], now.astimezone(local_time).hour)
    return result


@router.post("/api/observations", dependencies=[Depends(require_sensor)])
def add_observation(payload: ObservationInput, background_tasks: BackgroundTasks):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        # A real counter keeps wall time even while the dashboard shows the simulation.
        recorded_at = payload.recordedAt or (clock.now() if payload.source == "simulation" else clock.real_now())
        occupancy = max(0, current_occupancy(db, recorded_at, payload.source) + payload.arrivals - payload.departures)
        if occupancy > MAX_OCCUPANCY:
            raise HTTPException(status_code=400, detail="Occupancy exceeds supported range")
        inserted = db.execute(
            """INSERT INTO observations
               (recorded_at, arrivals, departures, occupancy, observed_wait_minutes,
                service_seconds, menu_category, event_id, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING
               RETURNING occupancy""",
            (
                clock.iso(recorded_at),
                payload.arrivals,
                payload.departures,
                occupancy,
                payload.observedWaitMinutes,
                payload.serviceSeconds,
                payload.menuCategory or None,
                str(payload.eventId) if payload.eventId else None,
                payload.source,
            ),
        ).fetchone()
        if inserted is None:
            return JSONResponse({"duplicate": True}, status_code=200)
    if payload.source == "sensor" and occupancy >= get_profile().occupancyAlertThreshold:
        background_tasks.add_task(send_pushover, occupancy)
    return JSONResponse({"occupancy": occupancy}, status_code=201)
