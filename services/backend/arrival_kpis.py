"""Compare the configured demand forecast with recorded, covered service intervals."""

from datetime import date, datetime, time, timedelta
from sqlite3 import Connection
from statistics import fmean

import clock
import datamode
from auth import require_admin
from cafeteria import WEEKDAYS, get_profile, minutes_of
from counter_coverage import covers
from database import connection
from fastapi import APIRouter, Depends
from observations import limit_heavy_read
from station_work import observed_utilization

router = APIRouter()
SERVICE_TARGET_MINUTES = 5
SERVICE_TARGET_SHARE = 0.9


def forecast_windows(db: Connection, profile, day: date, now: datetime, mode: datamode.Mode) -> list[dict]:
    midnight = datetime.combine(day, time.min, profile.zone)
    expected = profile.dailyCustomers[WEEKDAYS[day.weekday()]]
    weight = sum(interval.weight for interval in profile.arrivalIntervals)
    windows = []
    for interval in profile.arrivalIntervals:
        start = midnight + timedelta(minutes=minutes_of(interval.start))
        finish = midnight + timedelta(minutes=minutes_of(interval.end))
        through = min(finish, now)
        full = expected * interval.weight / weight if weight else None
        forecast = None
        observed = None
        difference = None
        state = "not-elapsed"
        if through > start:
            forecast = full * (through - start) / (finish - start) if full is not None else None
            count = db.execute(
                """SELECT COALESCE(SUM(arrivals), 0) FROM observations
                   WHERE source = ? AND recorded_at >= ?
                         AND COALESCE(captured_at, recorded_at) >= ? AND COALESCE(captured_at, recorded_at) < ?
                         AND COALESCE(available_at, recorded_at) <= ?""",
                (datamode.SOURCES[mode], clock.iso(start), clock.iso(start), clock.iso(through), clock.iso(now)),
            ).fetchone()[0]
            if mode == "live" and covers(db, start, through):
                state = "confirmed"
                observed = count
                difference = count - forecast if forecast is not None else None
            else:
                state = "partial" if count else "unavailable"
                observed = count or None
        windows.append(
            {
                "start": interval.start,
                "end": interval.end,
                "through": clock.iso(through) if through > start else None,
                "coverage": state,
                "forecast": round(full, 2) if full is not None else None,
                "forecastToDate": round(forecast, 2) if forecast is not None else None,
                "recordedArrivals": observed,
                "error": round(difference, 2) if difference is not None else None,
            }
        )
    return windows


def observed_service(db: Connection, profile, day: date, mode: datamode.Mode) -> dict:
    if mode != "live":
        return {"samples": 0, "shareWithinTarget": None}
    midnight = datetime.combine(day, time.min, profile.zone)
    start = midnight + timedelta(minutes=minutes_of(profile.openTime))
    end = midnight + timedelta(minutes=minutes_of(profile.closeTime))
    pairs = db.execute(
        "SELECT entry_at, payment_at FROM stopwatch_pairs WHERE entry_at >= ? AND entry_at < ?",
        (clock.iso(start), clock.iso(end)),
    ).fetchall()
    adjustment = sum(profile.service_seconds()) + profile.walkSeconds
    passed = sum(
        (datetime.fromisoformat(row["payment_at"]) - datetime.fromisoformat(row["entry_at"])).total_seconds()
        <= SERVICE_TARGET_MINUTES * 60 + adjustment
        for row in pairs
    )
    return {"samples": len(pairs), "shareWithinTarget": passed / len(pairs) if pairs else None}


@router.get("/api/admin/kpis/arrival-coverage", dependencies=[Depends(limit_heavy_read)])
def arrival_coverage(serviceDate: date | None = None, _: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    profile = get_profile()
    now = clock.now(mode=mode)
    day = serviceDate or now.astimezone(profile.zone).date()
    with connection() as db:
        windows = forecast_windows(db, profile, day, now, mode)
        utilization = observed_utilization(db, mode, day)
        observed = observed_service(db, profile, day, mode)
    errors = [window["error"] for window in windows if window["error"] is not None]
    return {
        "date": day,
        "mode": mode,
        "windows": windows,
        "matchedIntervals": len(errors),
        "meanAbsoluteError": round(fmean(abs(error) for error in errors), 2) if errors else None,
        "bias": round(fmean(errors), 2) if errors else None,
        "observedUtilization": utilization,
        "observedService": observed,
    }
