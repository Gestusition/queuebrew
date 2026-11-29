"""Shift plan routes: how many staff serve at the serving counter and the register, and when.

A date's plan is the one an admin saved, else the automatic plan (staffing.py), else the usual
staff of the cafeteria profile. The wait model and the virtual circuit read it. Plans are kept
per data mode, so a simulated day never changes the live plan of the same date.
"""

import datetime as dt
import json
from itertools import pairwise
from typing import Literal

import clock
import datamode
import staffing
from auth import limit_admin_write, require_admin
from cafeteria import CLOCK, get_profile, minutes_of
from database import as_utc, connection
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


class AutoPlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: dt.date


@router.get("/api/admin/shift-plan")
def get_shift_plan(date: dt.date | None = Query(default=None), _: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    profile = get_profile()
    day = date or service_date()
    rows, source = staffing.resolved_plan(mode, day)
    with connection() as db:
        saved = staffing.stored_plan(db, mode, day)
        # An unsaved date can start from the most recent earlier plan an admin saved.
        previous = db.execute(
            """SELECT service_date, plan FROM shift_plans WHERE mode = ? AND service_date < ? AND source = 'manual'
               ORDER BY service_date DESC LIMIT 1""",
            (mode, day.isoformat()),
        ).fetchone()
    return {
        "date": day.isoformat(),
        "today": service_date().isoformat(),
        "mode": mode,
        "source": source,
        "saved": source == "manual",
        "rows": rows,
        "updatedAt": as_utc(saved["updated_at"]) if saved and source == "manual" else None,
        "updatedBy": saved["updated_by"] if saved and source == "manual" else None,
        "previous": {"date": previous["service_date"], "rows": json.loads(previous["plan"])} if previous else None,
        "maxStaff": MAX_STAFF,
        "autoStaffing": profile.autoStaffing,
        "suggestion": staffing.cached_suggestion(mode, profile, day),
    }


@router.post("/api/admin/shift-plan", dependencies=[Depends(limit_admin_write)])
def save_shift_plan(payload: ShiftPlanInput, admin: dict = Depends(require_admin)):
    rows = [row.model_dump() for row in payload.rows]
    staffing.store_plan(datamode.current_mode(), payload.date, rows, "manual", admin["email"])
    return get_shift_plan(payload.date, admin)


@router.post("/api/admin/shift-plan/auto", dependencies=[Depends(limit_admin_write)])
def use_automatic_plan(payload: AutoPlanInput, admin: dict = Depends(require_admin)):
    """Drop the date's saved plan, so automatic staffing (when on) plans it again."""
    with connection() as db:
        db.execute(
            "DELETE FROM shift_plans WHERE service_date = ? AND mode = ?",
            (payload.date.isoformat(), datamode.current_mode()),
        )
    return get_shift_plan(payload.date, admin)
