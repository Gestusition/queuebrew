from collections import defaultdict
from datetime import datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from config import PUSHOVER_APP_TOKEN, PUSHOVER_USER_KEY, require_key
from database import as_utc, connection, utc_now
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from model import prediction
from notifications import send_pushover
from pydantic import BaseModel, ConfigDict, Field, model_validator

router = APIRouter()
LOCAL_TIME = ZoneInfo("Europe/Istanbul")


def sensor_guard(request: Request) -> None:
    require_key(request, "sensor")


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrivals: int = Field(default=0, ge=0, le=1000, strict=True)
    departures: int = Field(default=0, ge=0, le=1000, strict=True)
    observedWaitMinutes: float | None = Field(default=None, ge=0, le=180)
    serviceSeconds: float | None = Field(default=None, gt=0, le=3600)
    menuCategory: str = ""
    eventId: UUID | None = None

    @model_validator(mode="after")
    def valid_measurement(self):
        if self.menuCategory not in ("", "standard", "special"):
            raise ValueError("Invalid menu category")
        if (
            self.arrivals == 0
            and self.departures == 0
            and self.observedWaitMinutes is None
            and self.serviceSeconds is None
        ):
            raise ValueError("Empty observation")
        return self


@router.get("/api/dashboard")
def dashboard():
    with connection() as db:
        latest = db.execute(
            """SELECT occupancy, arrivals, departures, recorded_at, source
               FROM observations WHERE source <> 'demo'
               ORDER BY recorded_at DESC, id DESC LIMIT 1"""
        ).fetchone()
        waiting_tickets = db.execute("SELECT COUNT(*) FROM tickets WHERE status = 'waiting'").fetchone()[0]
        result = {
            "occupancy": int(latest["occupancy"]) if latest else 0,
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
        }
        if latest:
            now = datetime.now(LOCAL_TIME)
            start_local = now.replace(hour=0, minute=0, second=0, microsecond=0)
            start_utc = start_local.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
            end_utc = (
                (start_local + timedelta(days=1))
                .astimezone(timezone.utc)
                .isoformat(timespec="microseconds")
                .replace("+00:00", "Z")
            )
            today_rows = db.execute(
                """SELECT recorded_at, arrivals, occupancy FROM observations
                   WHERE source <> 'demo' AND recorded_at >= ? AND recorded_at < ?
                   ORDER BY recorded_at DESC, id DESC""",
                (start_utc, end_utc),
            ).fetchall()
            result["todayArrivals"] = sum(int(row["arrivals"]) for row in today_rows)
            result["trend"] = [
                {
                    "label": datetime.fromisoformat(row["recorded_at"].replace("Z", "+00:00"))
                    .astimezone(LOCAL_TIME)
                    .strftime("%H:%M"),
                    "occupancy": int(row["occupancy"]),
                }
                for row in reversed(today_rows[:12])
            ]
            cutoff = (
                (datetime.now(timezone.utc) - timedelta(days=31))
                .isoformat(timespec="microseconds")
                .replace("+00:00", "Z")
            )
            heat_rows = db.execute(
                """SELECT recorded_at, occupancy FROM observations
                   WHERE source <> 'demo' AND recorded_at >= ?""",
                (cutoff,),
            ).fetchall()
            buckets: dict[tuple[str, int], list[int]] = defaultdict(list)
            for row in heat_rows:
                local = datetime.fromisoformat(row["recorded_at"].replace("Z", "+00:00")).astimezone(LOCAL_TIME)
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
        result["prediction"] = prediction(result["occupancy"], datetime.now(LOCAL_TIME).hour)
    return result


@router.post("/api/observations", dependencies=[Depends(sensor_guard)])
def add_observation(payload: ObservationInput, background_tasks: BackgroundTasks):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        latest = db.execute(
            """SELECT occupancy FROM observations WHERE source <> 'demo'
               ORDER BY recorded_at DESC, id DESC LIMIT 1"""
        ).fetchone()
        occupancy = max(0, (int(latest[0]) if latest else 0) + payload.arrivals - payload.departures)
        if occupancy > 1000:
            raise HTTPException(status_code=400, detail="Occupancy exceeds supported range")
        inserted = db.execute(
            """INSERT INTO observations
               (recorded_at, arrivals, departures, occupancy, observed_wait_minutes,
                service_seconds, menu_category, event_id, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'sensor')
               ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING
               RETURNING occupancy""",
            (
                utc_now(),
                payload.arrivals,
                payload.departures,
                occupancy,
                payload.observedWaitMinutes,
                payload.serviceSeconds,
                payload.menuCategory or None,
                str(payload.eventId) if payload.eventId else None,
            ),
        ).fetchone()
        if inserted is None:
            return JSONResponse({"duplicate": True}, status_code=200)
    if occupancy >= 35:
        background_tasks.add_task(send_pushover, occupancy)
    return JSONResponse({"occupancy": occupancy}, status_code=201)
