"""Shift plan routes: how many staff serve at the serving counter and the register, and when.

Observed staffing overrides the plan during recorded intervals. The fallback is the admin plan,
then the automatic plan, then the usual staffing. Planned and observed schedules have separate
storage and remain partitioned by data mode.
"""

import datetime as dt
import json
from itertools import pairwise
from typing import Annotated, Literal

import actual_staffing
import clock
import datamode
import staffing
from auth import limit_admin_write, require_admin
from cafeteria import CLOCK, get_profile, minutes_of
from database import as_utc, connection, utc_now
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

router = APIRouter()
MAX_STAFF = 6
StaffCount = Annotated[int, Field(ge=1, le=MAX_STAFF, strict=True)]


class ShiftRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    station: Literal["serving", "payment"]
    start: str
    end: str
    staff: StaffCount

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


class ActualNowInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    serving: StaffCount
    payment: StaffCount
    expectedMode: datamode.Mode | None = None


class ConfirmActualInput(AutoPlanInput):
    expectedMode: datamode.Mode | None = None

    @field_validator("date", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if type(value) is dt.date:
            return value
        if isinstance(value, str):
            try:
                date = dt.date.fromisoformat(value)
                if date.isoformat() == value:
                    return date
            except ValueError:
                pass
        raise ValueError("Use a valid date in YYYY-MM-DD format")


def shift_plan_payload(mode: datamode.Mode, day: dt.date | None):
    profile = get_profile()
    today = clock.now(mode=mode).astimezone(profile.zone).date()
    day = day or today
    rows, source = staffing.planned_schedule(mode, day)
    with connection() as db:
        saved = staffing.stored_plan(db, mode, day)
        actual = actual_staffing.actual_plan(db, mode, day)
        # An unsaved date can start from the most recent earlier plan an admin saved.
        previous = db.execute(
            """SELECT service_date, plan FROM shift_plans WHERE mode = ? AND service_date < ? AND source = 'manual'
               ORDER BY service_date DESC LIMIT 1""",
            (mode, day.isoformat()),
        ).fetchone()
    return {
        "date": day.isoformat(),
        "today": today.isoformat(),
        "mode": mode,
        "source": source,
        "effectiveSource": "actual" if actual else source,
        "actual": actual,
        "saved": source == "manual",
        "rows": rows,
        "updatedAt": as_utc(saved["updated_at"]) if saved and source == "manual" else None,
        "updatedBy": saved["updated_by"] if saved and source == "manual" else None,
        "previous": {"date": previous["service_date"], "rows": json.loads(previous["plan"])} if previous else None,
        "maxStaff": MAX_STAFF,
        "autoStaffing": profile.autoStaffing,
        "suggestion": staffing.cached_suggestion(mode, profile, day),
    }


@router.get("/api/admin/shift-plan")
def get_shift_plan(date: dt.date | None = Query(default=None), _: dict = Depends(require_admin)):
    return shift_plan_payload(datamode.current_mode(), date)


@router.post("/api/admin/shift-plan", dependencies=[Depends(limit_admin_write)])
def save_shift_plan(payload: ShiftPlanInput, admin: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    rows = [row.model_dump() for row in payload.rows]
    staffing.store_plan(mode, payload.date, rows, "manual", admin["email"])
    return shift_plan_payload(mode, payload.date)


@router.post("/api/admin/shift-plan/auto", dependencies=[Depends(limit_admin_write)])
def use_automatic_plan(payload: AutoPlanInput, _: dict = Depends(require_admin)):
    """Drop the date's saved plan, so automatic staffing (when on) plans it again."""
    mode = datamode.current_mode()
    with connection() as db:
        db.execute(
            "DELETE FROM shift_plans WHERE service_date = ? AND mode = ?",
            (payload.date.isoformat(), mode),
        )
    return shift_plan_payload(mode, payload.date)


def active_mode(expected: datamode.Mode | None) -> datamode.Mode:
    mode = datamode.current_mode()
    if expected is not None and expected != mode:
        raise HTTPException(status_code=409, detail="Staffing mode changed. Reload and try again.")
    return mode


@router.post("/api/admin/shift-plan/actual-now", dependencies=[Depends(limit_admin_write)])
def record_actual_staffing(payload: ActualNowInput, admin: dict = Depends(require_admin)):
    mode = active_mode(payload.expectedMode)
    profile = get_profile()
    # Read the simulation clock before the SQLite write lock. Simulation can persist its clock
    # while holding its own lock. Observations sort by captured times even if inserts interleave.
    observed_at = clock.now(mode=mode)
    local = observed_at.astimezone(profile.zone)
    day = local.date()
    start = local.strftime("%H:%M")
    if not profile.openTime <= start < profile.closeTime:
        raise HTTPException(status_code=409, detail="Record staffing during cafeteria service hours")

    recorded_at = utc_now()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        confirmation = db.execute(
            "SELECT 1 FROM actual_shift_confirmations WHERE service_date = ? AND mode = ?",
            (day.isoformat(), mode),
        ).fetchone()
        if confirmation:
            raise HTTPException(status_code=409, detail="Actual staffing is already confirmed")
        db.execute(
            """INSERT INTO actual_shift_changes
                 (service_date, mode, start_time, close_time, serving, payment, observed_at, recorded_at, recorded_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                day.isoformat(),
                mode,
                start,
                profile.closeTime,
                payload.serving,
                payload.payment,
                clock.iso(observed_at),
                recorded_at,
                admin["email"],
            ),
        )
    return {**shift_plan_payload(mode, day), "effectiveFrom": start}


@router.post("/api/admin/shift-plan/actual/confirm", dependencies=[Depends(limit_admin_write)])
def confirm_actual_staffing(payload: ConfirmActualInput, admin: dict = Depends(require_admin)):
    mode = active_mode(payload.expectedMode)
    today = service_date(clock.now(mode=mode))
    if payload.date >= today:
        raise HTTPException(status_code=409, detail="Confirm staffing after the cafeteria day ends")

    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        recorded = db.execute(
            "SELECT 1 FROM actual_shift_changes WHERE service_date = ? AND mode = ? LIMIT 1",
            (payload.date.isoformat(), mode),
        ).fetchone()
        if not recorded:
            raise HTTPException(status_code=404, detail="No actual staffing was recorded for that date")
        db.execute(
            """INSERT INTO actual_shift_confirmations (service_date, mode, confirmed_at, confirmed_by)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(service_date, mode) DO NOTHING""",
            (payload.date.isoformat(), mode, utc_now(), admin["email"]),
        )
    return shift_plan_payload(mode, payload.date)
