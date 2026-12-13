"""Replay an observed service date under independent draft staffing plans."""

from bisect import bisect_left
from datetime import date, datetime, time, timedelta

import datamode
import model
import staffing
import wait_model
from auth import require_admin
from cafeteria import get_profile
from database import connection
from fastapi import APIRouter, Depends
from metrics import extra_staff_minutes, wait_metrics
from observations import limit_heavy_read
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from shifts import ShiftPlanInput, ShiftRow

router = APIRouter()


class CandidatePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=40)
    rows: list[ShiftRow] = Field(max_length=30)


class ComparisonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    plans: list[CandidatePlan] = Field(min_length=1, max_length=3)

    @field_validator("date")
    @classmethod
    def valid_day_bounds(cls, day: date) -> date:
        if day in {date.min, date.max}:
            raise ValueError("Choose a service date with valid day boundaries")
        return day

    @model_validator(mode="after")
    def use_shift_plan_validation(self):
        for plan in self.plans:
            plan.rows = ShiftPlanInput(date=self.date, rows=plan.rows).rows
        return self


def preview_plan(plan, entries, buckets, usual, seconds, threshold):
    rows = [row.model_dump() for row in plan.rows]
    waits = None
    if any(first != last for _, _, first, last in buckets):
        schedule = wait_model.schedule(rows, usual, seconds)
        try:
            waits = wait_model.estimates_for_entries(entries, schedule, seconds)
        except wait_model.ModelLoadError:
            pass

    results = []
    for start, end, first, last in buckets:
        estimates = wait_metrics(waits[first:last] if waits is not None else [], threshold)
        results.append(
            {
                "start": staffing.clock_text(start),
                "end": staffing.clock_text(end),
                "recordedEntries": last - first,
                "estimatedEntries": estimates["count"],
                "meanWaitMinutes": estimates["meanWaitMinutes"],
                "p90WaitMinutes": estimates["p90WaitMinutes"],
                "shareOverAlert": estimates["shareOverAlert"],
                "extraStaffMinutes": extra_staff_minutes(rows, usual, start, end),
            }
        )
    return {"label": plan.label, "halfHours": results}


@router.post("/api/admin/shift-plan/compare", dependencies=[Depends(limit_heavy_read)])
def compare_shift_plans(payload: ComparisonInput, _: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    profile = get_profile()
    start = datetime.combine(payload.date, time.min, profile.zone)
    end = start + timedelta(days=1) - timedelta(microseconds=1)
    with connection() as db:
        db.execute("PRAGMA query_only = ON")
        timestamps = model.entry_times(db, datamode.SOURCES[mode], start, end)
    entries = sorted(model.local_minutes(moment, profile.zone) for moment in timestamps)
    # Early arrivals still contribute to the simulated queue. Later arrivals cannot affect a reported interval.
    entries = entries[: bisect_left(entries, wait_model.CLOSE_MINUTE)]
    buckets = [
        (lower, upper, bisect_left(entries, lower), bisect_left(entries, upper))
        for lower, upper in staffing.slots(profile)
    ]
    usual = profile.usual_staff()
    seconds = profile.service_seconds()
    threshold = profile.waitAlertMinutes
    return {
        "date": payload.date,
        "mode": mode,
        "waitAlertMinutes": threshold,
        "plans": [preview_plan(plan, entries, buckets, usual, seconds, threshold) for plan in payload.plans],
    }
