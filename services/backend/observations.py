"""Door sensor crossings and the dashboard built from them.

The counter at the cafeteria door reports entries and exits. The wait model uses only entries:
people who leave have finished eating, so exits say nothing about the serving line. Exits are
stored as raw readings.
"""

from collections import defaultdict
from datetime import datetime, timedelta
from uuid import UUID

import clock
import datamode
import simulation
from auth import require_sensor, require_user
from cafeteria import get_profile
from config import HISTORY_DAYS
from database import as_utc, connection
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from model import current_estimate
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from ratelimit import HEAVY_READ, by_user
from shifts import day_start

router = APIRouter()
limit_heavy_read = by_user(HEAVY_READ, require_user)
MAX_CROSSINGS = 100
MAX_SIMULATION_BATCH = 10000


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrivals: int = Field(default=0, ge=0, le=MAX_CROSSINGS, strict=True)
    departures: int = Field(default=0, ge=0, le=MAX_CROSSINGS, strict=True)
    eventId: UUID | None = None
    capturedAt: AwareDatetime | None = None
    streamId: UUID | None = None

    @model_validator(mode="after")
    def not_empty(self):
        if self.arrivals == 0 and self.departures == 0:
            raise ValueError("Empty observation")
        if self.streamId is not None and (self.capturedAt is None or self.eventId is None):
            raise ValueError("A counter stream requires a timestamp and event ID")
        return self


class SimulatedEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recordedAt: datetime
    arrivals: int = Field(default=1, ge=0, le=MAX_CROSSINGS, strict=True)
    departures: int = Field(default=0, ge=0, le=MAX_CROSSINGS, strict=True)

    @field_validator("recordedAt")
    @classmethod
    def within_simulated_day(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("recordedAt needs a time zone")
        now = clock.now()
        if not now - timedelta(days=1) <= value <= now + timedelta(minutes=1):
            raise ValueError("recordedAt is outside the simulated day")
        return value

    @model_validator(mode="after")
    def not_empty(self):
        if self.arrivals == 0 and self.departures == 0:
            raise ValueError("Empty simulated observation")
        return self


class SimulatedEntries(BaseModel):
    model_config = ConfigDict(extra="forbid")
    eventId: UUID
    entries: list[SimulatedEntry] = Field(min_length=1, max_length=MAX_SIMULATION_BATCH)
    simulationEpoch: int | None = Field(default=None, ge=0, strict=True)


@router.get("/api/dashboard", dependencies=[Depends(limit_heavy_read)])
def dashboard(_: dict = Depends(require_user)):
    profile = get_profile()
    zone = profile.zone
    now = clock.now()
    source = datamode.observation_source()
    with connection() as db:
        latest = db.execute(
            """SELECT recorded_at FROM observations WHERE source = ? AND arrivals > 0
               ORDER BY recorded_at DESC, id DESC LIMIT 1""",
            (source,),
        ).fetchone()
        history = db.execute(
            """SELECT recorded_at, arrivals FROM observations
               WHERE source = ? AND arrivals > 0 AND recorded_at >= ? AND recorded_at <= ?""",
            (source, clock.iso(now - timedelta(days=HISTORY_DAYS + 1)), clock.iso(now)),
        ).fetchall()
        # Shown as a door count only; exits never feed the estimate.
        exits = db.execute(
            """SELECT COALESCE(SUM(departures), 0) AS total FROM observations
               WHERE source = ? AND departures > 0 AND recorded_at >= ? AND recorded_at <= ?""",
            (source, clock.iso(day_start(now)), clock.iso(now)),
        ).fetchone()
    buckets: dict[tuple[str, int], int] = defaultdict(int)
    for row in history:
        local = datetime.fromisoformat(row["recorded_at"]).astimezone(zone)
        buckets[(local.date().isoformat(), local.hour)] += int(row["arrivals"])
    return {
        "hasData": latest is not None,
        "lastEntryAt": as_utc(latest["recorded_at"]) if latest else None,
        "dataSource": source,
        "estimate": current_estimate(now),
        "exitsToday": int(exits["total"]),
        "heatmap": [{"day": day, "hour": hour, "entries": count} for (day, hour), count in sorted(buckets.items())],
        "now": clock.iso(now),
    }


@router.post("/api/observations", dependencies=[Depends(require_sensor)])
def add_observation(payload: ObservationInput):
    # The real counter keeps wall time, also while the apps show the simulation.
    received = clock.real_now()
    captured = payload.capturedAt
    if captured and (payload.eventId is None or not received - timedelta(minutes=5) <= captured <= received):
        raise HTTPException(400, "Capture timestamp must precede receipt by at most five minutes and have an event ID")
    with connection() as db:
        inserted = db.execute(
            """INSERT INTO observations (recorded_at, arrivals, departures, event_id, source, captured_at, available_at,
                counter_stream_id)
               VALUES (?, ?, ?, ?, 'sensor', ?, ?, ?)
               ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING
               RETURNING id""",
            (
                clock.iso(received),
                payload.arrivals,
                payload.departures,
                str(payload.eventId) if payload.eventId else None,
                clock.iso(captured) if captured else None,
                clock.iso(received),
                str(payload.streamId) if payload.streamId else None,
            ),
        ).fetchone()
    if inserted is None:
        return JSONResponse({"duplicate": True}, status_code=200)
    return JSONResponse({"recorded": True}, status_code=201)


@router.post(
    "/api/simulation/observations",
    dependencies=[Depends(require_sensor), Depends(simulation.require_enabled)],
)
def add_simulated_entries(batch: SimulatedEntries):
    # Not rate limited: the virtual circuit posts one batch per poll however fast the clock runs.
    available, current_epoch = simulation.clock_and_epoch()
    if batch.simulationEpoch is not None and batch.simulationEpoch != current_epoch:
        raise HTTPException(409, "Simulation clock changed. Fetch a current clock before sending observations.")
    inserted = 0
    with connection() as db:
        for index, item in enumerate(batch.entries):
            cursor = db.execute(
                """INSERT INTO observations
                   (recorded_at, arrivals, departures, event_id, source, available_at, simulation_epoch)
                   VALUES (?, ?, ?, ?, 'simulation', ?, ?)
                   ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING""",
                (
                    clock.iso(item.recordedAt),
                    item.arrivals,
                    item.departures,
                    f"{batch.eventId}:{index}",
                    clock.iso(max(available, item.recordedAt)),
                    current_epoch,
                ),
            )
            inserted += cursor.rowcount
    if inserted == 0:
        return JSONResponse({"duplicate": True}, status_code=200)
    return JSONResponse({"inserted": inserted}, status_code=201)
