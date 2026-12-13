"""Independent field observations for checking the wait model."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from re import fullmatch
from statistics import fmean

import clock
import datamode
import model
import staffing
import wait_model
from auth import limit_admin_write, require_admin
from cafeteria import get_profile
from database import connection, utc_now
from fastapi import APIRouter, Depends, HTTPException
from observations import limit_heavy_read
from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator
from pydantic_core import PydanticCustomError

router = APIRouter(prefix="/api/admin/model/stopwatch")
ENTRY_TOLERANCE_SECONDS = 5


class StopwatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entryAt: AwareDatetime
    paymentAt: AwareDatetime

    @field_validator("entryAt", "paymentAt", mode="before")
    @classmethod
    def timestamp_with_offset(cls, value):
        pattern = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})"
        if not isinstance(value, str) or not fullmatch(pattern, value):
            raise PydanticCustomError("timestamp_with_offset", "Supply a date and time with an explicit UTC offset")
        return value


def compare_samples(pairs, entries, profile, schedule):
    """Score a recorded crossing once or evaluate one independent entry-time probe."""
    minutes = [model.local_minutes(moment, profile.zone) for moment in entries]
    seconds = profile.service_seconds()
    service = sum(seconds) / 60
    walk = profile.walkSeconds / 60
    assigned = set()
    predicted = None
    unavailable = False
    buckets = defaultdict(list)
    for entry, payment in pairs:
        entered = model.local_minutes(entry, profile.zone)
        elapsed = (payment - entry).total_seconds() / 60
        queue = max(0.0, elapsed - service - walk)
        estimate = None
        if minutes and not unavailable and wait_model.OPEN_MINUTE <= entered < wait_model.CLOSE_MINUTE:
            tolerance = timedelta(seconds=ENTRY_TOLERANCE_SECONDS)
            lower, upper = bisect_left(entries, entry - tolerance), bisect_right(entries, entry + tolerance)
            match = min(
                (index for index in range(lower, upper) if index not in assigned),
                key=lambda index: (abs(entries[index] - entry), index),
                default=None,
            )
            try:
                if match is not None:
                    if predicted is None:
                        predicted = wait_model.estimates_for_entries(minutes, schedule, seconds)
                    assigned.add(match)
                    estimate = float(predicted[match])
                else:
                    prefix = minutes[: bisect_right(entries, entry)]
                    if prefix:
                        estimate = float(wait_model.estimates_for_entries([*prefix, entered], schedule, seconds)[-1])
            except wait_model.ModelLoadError:
                unavailable = True
        slot = int(entered) // 30 * 30
        buckets[slot].append((elapsed, queue, estimate))

    rows = []
    for slot, observations in sorted(buckets.items()):
        samples = [(estimate, estimate, queue) for _, queue, estimate in observations if estimate is not None]
        comparison = model.summary(samples)
        rows.append(
            {
                "start": f"{slot // 60:02d}:{slot % 60:02d}",
                "pairCount": len(observations),
                "comparedCount": comparison["count"],
                "elapsedMinutes": round(fmean(elapsed for elapsed, _, _ in observations), 2),
                "adjustedQueueMinutes": round(fmean(queue for _, queue, _ in observations), 2),
                "predictedQueueMinutes": comparison["estimateMinutes"],
                "maeMinutes": comparison["maeMinutes"],
                "biasMinutes": comparison["biasMinutes"],
            }
        )
    return rows


@router.get("", dependencies=[Depends(limit_heavy_read)])
def get_stopwatch_summary(date: date | None = None, _: dict = Depends(require_admin)):
    profile = get_profile()
    today = clock.real_now().astimezone(profile.zone).date()
    day = date or today
    if datamode.is_simulation():
        return {"date": day, "mode": "simulation", "halfHours": []}
    start = datetime.combine(day, time.min, tzinfo=profile.zone)
    end = start + timedelta(days=1)
    with connection() as db:
        raw = db.execute(
            "SELECT entry_at, payment_at FROM stopwatch_pairs WHERE entry_at >= ? AND entry_at < ? ORDER BY entry_at, id",
            (clock.iso(start), clock.iso(end)),
        ).fetchall()
        entries = model.entry_times(db, "sensor", start, end - timedelta(microseconds=1)) if raw else []
    pairs = [(datetime.fromisoformat(row["entry_at"]), datetime.fromisoformat(row["payment_at"])) for row in raw]
    schedule = (
        wait_model.schedule(
            staffing.resolved_plan("live", day, generate=False)[0], profile.usual_staff(), profile.service_seconds()
        )
        if pairs
        else {}
    )
    return {"date": day, "mode": "live", "halfHours": compare_samples(pairs, entries, profile, schedule)}


@router.post("", status_code=201, dependencies=[Depends(limit_admin_write)])
def record_stopwatch_pair(payload: StopwatchInput, admin: dict = Depends(require_admin)):
    if datamode.is_simulation():
        raise HTTPException(status_code=409, detail="Switch to live mode to record a physical stopwatch pair")
    if payload.paymentAt <= payload.entryAt or payload.paymentAt > clock.real_now():
        raise HTTPException(status_code=400, detail="Payment must follow entry and must not be in the future")
    with connection() as db:
        row = db.execute(
            "INSERT INTO stopwatch_pairs (entry_at, payment_at, recorded_at, recorded_by) VALUES (?, ?, ?, ?)",
            (clock.iso(payload.entryAt), clock.iso(payload.paymentAt), utc_now(), admin["email"]),
        )
    return {"id": row.lastrowid, "date": payload.entryAt.astimezone(get_profile().zone).date()}
