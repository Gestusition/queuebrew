"""Daily shift plans: how many staff serve at each station, and when.

Admins enter the plan for a service date in Admin settings. The wait model and the virtual
circuit read it; a station without a row for some time has its usual staff from the cafeteria
profile then. Plans are kept per
data mode, so a simulated day never changes the live plan of the same date.
"""

import datetime as dt
import json
from itertools import pairwise
from typing import Literal

import clock
import datamode
from auth import limit_admin_write, require_admin
from cafeteria import CLOCK, get_profile, minutes_of
from database import as_utc, connection, utc_now
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

router = APIRouter()
MAX_STAFF = 6


class ShiftRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    station: Literal["serving", "payment"]
    start: str
    end: str
    staff: int = Field(ge=1, le=MAX_STAFF, strict=True)

    @field_validator("start", "end")
    @classmethod
    def clock_time(cls, value: str) -> str:
        if not CLOCK.fullmatch(value):
            raise ValueError("Use HH:MM")
        return value

    @model_validator(mode="after")
    def ordered(self):
        if minutes_of(self.end) <= minutes_of(self.start):
            raise ValueError("Shift end must be after its start")
        return self


class ShiftPlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: dt.date
    rows: list[ShiftRow] = Field(max_length=30)

    @model_validator(mode="after")
    def no_overlap(self):
        for station in ("serving", "payment"):
            rows = sorted((row for row in self.rows if row.station == station), key=lambda row: minutes_of(row.start))
            for previous, current in pairwise(rows):
                if minutes_of(current.start) < minutes_of(previous.end):
                    raise ValueError(f"Shifts at the {station} station overlap")
        self.rows = sorted(self.rows, key=lambda row: (row.station != "serving", minutes_of(row.start)))
        return self


def service_date(moment: dt.datetime | None = None) -> dt.date:
    """Local date of `moment` (default: now on the active clock)."""
    return (moment or clock.now()).astimezone(get_profile().zone).date()


def day_start(moment: dt.datetime) -> dt.datetime:
    """Local midnight of the service day containing `moment`. Entry counts restart there."""
    return moment.astimezone(get_profile().zone).replace(hour=0, minute=0, second=0, microsecond=0)


def staff_now(rows: list[dict], usual_staff: dict[str, int], minute: float) -> dict[str, int]:
    """People at the serving counter and the register at `minute` (after local midnight)."""
    staff = dict(usual_staff)
    for row in rows:
        if minutes_of(row["start"]) <= minute < minutes_of(row["end"]):
            staff[row["station"]] = int(row["staff"])
    return staff


def rows_for(db, mode: str, day: dt.date) -> list[dict]:
    """The saved plan of `day`, or no rows (every station has its usual staff)."""
    row = db.execute(
        "SELECT plan FROM shift_plans WHERE service_date = ? AND mode = ?",
        (day.isoformat(), mode),
    ).fetchone()
    return json.loads(row["plan"]) if row else []


@router.get("/api/admin/shift-plan")
def get_shift_plan(date: dt.date | None = Query(default=None), _: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    day = date or service_date()
    with connection() as db:
        saved = db.execute(
            "SELECT plan, updated_at, updated_by FROM shift_plans WHERE service_date = ? AND mode = ?",
            (day.isoformat(), mode),
        ).fetchone()
        # An unsaved date starts from the most recent earlier plan, so a routine day is one click.
        previous = db.execute(
            """SELECT service_date, plan FROM shift_plans WHERE mode = ? AND service_date < ?
               ORDER BY service_date DESC LIMIT 1""",
            (mode, day.isoformat()),
        ).fetchone()
    return {
        "date": day.isoformat(),
        "today": service_date().isoformat(),
        "mode": mode,
        "saved": saved is not None,
        "rows": json.loads(saved["plan"]) if saved else [],
        "updatedAt": as_utc(saved["updated_at"]) if saved else None,
        "updatedBy": saved["updated_by"] if saved else None,
        "previous": {"date": previous["service_date"], "rows": json.loads(previous["plan"])} if previous else None,
        "maxStaff": MAX_STAFF,
    }


@router.post("/api/admin/shift-plan", dependencies=[Depends(limit_admin_write)])
def save_shift_plan(payload: ShiftPlanInput, admin: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    rows = [row.model_dump() for row in payload.rows]
    with connection() as db:
        db.execute(
            """INSERT INTO shift_plans (service_date, mode, plan, updated_at, updated_by) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(service_date, mode) DO UPDATE SET plan = excluded.plan,
                 updated_at = excluded.updated_at, updated_by = excluded.updated_by""",
            (payload.date.isoformat(), mode, json.dumps(rows), utc_now(), admin["email"]),
        )
    return get_shift_plan(payload.date, admin)
