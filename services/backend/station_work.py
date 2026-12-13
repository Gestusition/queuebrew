"""Actual work observations and the published IE staffing reference."""

from datetime import date
from itertools import pairwise
from sqlite3 import Connection
from typing import Literal

import actual_staffing
import clock
import datamode
import staffing
from auth import limit_admin_write, require_admin
from cafeteria import get_profile, minutes_of
from database import connection, utc_now
from fastapi import APIRouter, Depends, HTTPException
from observations import limit_heavy_read
from pydantic import BaseModel, ConfigDict, Field, model_validator
from shifts import MAX_STAFF

router = APIRouter(prefix="/api/admin/shift-plan/work-samples")
STATIONS = ("serving", "payment")
CLOCK = r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"


class WorkInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    date: date
    expectedMode: datamode.Mode
    station: Literal["serving", "payment"]
    start: str = Field(pattern=CLOCK)
    end: str = Field(pattern=CLOCK)
    staffedMinutes: float = Field(ge=0, strict=True)
    busyMinutes: float = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def totals_fit_interval(self):
        duration = minutes_of(self.end) - minutes_of(self.start)
        if duration <= 0 or not self.busyMinutes <= self.staffedMinutes <= duration * MAX_STAFF:
            raise ValueError("Use an ordered interval and busy minutes no greater than staffed capacity")
        return self


def observed_utilization(db: Connection, mode: str, day: date) -> list[dict]:
    rows = db.execute(
        """SELECT station, SUM(staffed_minutes) AS staffed, SUM(busy_minutes) AS busy, COUNT(*) AS samples
           FROM station_work_samples WHERE service_date = ? AND mode = ? GROUP BY station""",
        (day.isoformat(), mode),
    )
    return [
        {
            "station": row["station"],
            "staffedMinutes": round(row["staffed"], 2),
            "busyMinutes": round(row["busy"], 2),
            "utilization": row["busy"] / row["staffed"] if row["staffed"] else None,
            "samples": row["samples"],
        }
        for row in rows
    ]


def record_sample(db: Connection, payload: WorkInput, mode: str, operator: str) -> None:
    key = (payload.date.isoformat(), mode, payload.station)
    overlap = db.execute(
        """SELECT 1 FROM station_work_samples WHERE service_date = ? AND mode = ? AND station = ?
           AND start_time < ? AND end_time > ? AND NOT (start_time = ? AND end_time = ?)""",
        (*key, payload.end, payload.start, payload.start, payload.end),
    ).fetchone()
    if overlap:
        raise HTTPException(409, "Observation overlaps an existing interval for this station")
    db.execute(
        """INSERT INTO station_work_samples
           (service_date, mode, station, start_time, end_time, staffed_minutes, busy_minutes, recorded_at, recorded_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (service_date, mode, station, start_time, end_time)
           DO UPDATE SET staffed_minutes = excluded.staffed_minutes, busy_minutes = excluded.busy_minutes,
                         recorded_at = excluded.recorded_at, recorded_by = excluded.recorded_by""",
        (*key, payload.start, payload.end, payload.staffedMinutes, payload.busyMinutes, utc_now(), operator),
    )


def ie_reference(day: date) -> list[dict]:
    rows = [
        {"station": "serving", "start": "12:00", "end": "12:30", "staff": 4},
        {"station": "serving", "start": "12:30", "end": "13:00", "staff": 3},
        {"station": "payment", "start": "12:00", "end": "12:30", "staff": 2},
    ]
    # The weekday variant uses the published 500-person schedule.
    if day.weekday() <= 2:
        rows.insert(0, {"station": "serving", "start": "11:30", "end": "12:00", "staff": 3})
    return rows


def count_at(rows: list[dict], station: str, time: str, fallback: int | None) -> int | None:
    return next(
        (row["staff"] for row in rows if row["station"] == station and row["start"] <= time < row["end"]),
        fallback,
    )


def staffing_comparison(
    profile, day: date, planned: list[dict], actual: list[dict], observed_through: str
) -> list[dict]:
    reference = ie_reference(day)
    baseline = {"serving": 2, "payment": 1}
    usual = profile.usual_staff()
    result = []
    for station in STATIONS:
        boundaries = {profile.openTime, profile.closeTime}
        for row in (*reference, *planned, *actual):
            if row["station"] == station:
                boundaries.update((row["start"], row["end"]))
        boundaries.add(observed_through)
        ordered = sorted(time for time in boundaries if profile.openTime <= time <= profile.closeTime)
        for start, end in pairwise(ordered):
            ie = count_at(reference, station, start, baseline[station])
            observed = count_at(actual, station, start, None) if end <= observed_through else None
            result.append(
                {
                    "station": station,
                    "start": start,
                    "end": end,
                    "ie": ie,
                    "planned": count_at(planned, station, start, usual[station]),
                    "actual": observed,
                    "actualMinusIe": None if observed is None else observed - ie,
                }
            )
    return result


@router.get("", dependencies=[Depends(limit_heavy_read)])
def work_report(date: date, _: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    profile = get_profile()
    now = clock.now(mode=mode).astimezone(profile.zone)
    planned, _ = staffing.planned_schedule(mode, date, generate=False)
    observed_through = profile.closeTime if date < now.date() else now.strftime("%H:%M")
    with connection() as db:
        actual = actual_staffing.actual_plan(db, mode, date)
        utilization = observed_utilization(db, mode, date)
    return {
        "date": date,
        "mode": mode,
        "reference": "S4 with the early main-dish helper" if date.weekday() <= 2 else "S4",
        "actualConfirmed": bool(actual and actual["confirmedAt"]),
        "comparison": staffing_comparison(profile, date, planned, actual["rows"] if actual else [], observed_through),
        "observedUtilization": utilization,
    }


@router.post("", dependencies=[Depends(limit_admin_write)])
def save_work_sample(payload: WorkInput, admin: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    if payload.expectedMode != mode:
        raise HTTPException(409, "Data mode changed; reload and try again")
    profile = get_profile()
    now = clock.now(mode=mode).astimezone(profile.zone)
    if payload.date > now.date() or (payload.date == now.date() and payload.end > now.strftime("%H:%M")):
        raise HTTPException(409, "Only completed observation intervals can be saved")
    if payload.start < profile.openTime or payload.end > profile.closeTime:
        raise HTTPException(400, "Observation interval must be within configured service hours")
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        record_sample(db, payload, mode, admin["email"])
    return {"saved": True}
