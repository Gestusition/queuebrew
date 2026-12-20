"""Daily operational metrics using recorded arrivals and effective staffing."""

from collections import defaultdict
from datetime import datetime, time, timedelta

import clock
import datamode
import model
import staffing
import wait_model
from arrival_kpis import SERVICE_TARGET_MINUTES, SERVICE_TARGET_SHARE
from auth import require_admin
from cafeteria import get_profile, minutes_of
from config import HISTORY_DAYS
from database import connection
from fastapi import APIRouter, Depends, Query
from metrics import extra_staff_minutes, wait_metrics
from observations import limit_heavy_read

router = APIRouter()


@router.get("/api/admin/kpis", dependencies=[Depends(limit_heavy_read)])
def get_kpis(days: int = Query(default=HISTORY_DAYS, ge=1, le=HISTORY_DAYS), _: dict = Depends(require_admin)):
    mode = datamode.current_mode()
    now = clock.now(mode=mode)
    profile = get_profile()
    zone = profile.zone
    today = now.astimezone(zone).date()
    first_day = today - timedelta(days=days - 1)
    first_midnight = datetime.combine(first_day, time.min, zone)
    with connection() as db:
        entries = model.entry_times(db, datamode.SOURCES[mode], first_midnight, now)
    by_date = defaultdict(list)
    for moment in entries:
        by_date[moment.astimezone(zone).date()].append(model.local_minutes(moment, zone))
    register = model.field_check(include_days=True, mode=mode, now=now)["byDay"] if by_date else {}
    opening, closing = minutes_of(profile.openTime), minutes_of(profile.closeTime)
    usual = profile.usual_staff()
    means = profile.service_seconds()
    result = []
    for day, minutes in sorted(by_date.items(), reverse=True):
        rows, source = staffing.resolved_plan(mode, day, generate=False)
        cutoff = min(closing, model.local_minutes(now, zone)) if day == today else closing
        selected = [
            index for index, minute in enumerate(minutes) if wait_model.OPEN_MINUTE <= minute < wait_model.CLOSE_MINUTE
        ]
        waits = []
        if selected:
            try:
                predicted = wait_model.estimates_for_entries(minutes, wait_model.schedule(rows, usual, means), means)
                waits = [predicted[index] for index in selected]
            except wait_model.ModelLoadError:
                pass
        observations = wait_metrics(waits, profile.waitAlertMinutes)
        check = register.get(day.isoformat(), {})
        result.append(
            {
                "date": day,
                "recordedEntries": len(minutes),
                "eligibleEntries": len(selected),
                "estimatedEntries": observations["count"],
                "meanWaitMinutes": observations["meanWaitMinutes"],
                "highestWaitMinutes": observations["highestWaitMinutes"],
                "shareOverAlert": observations["shareOverAlert"],
                "modeledWithinServiceTarget": (
                    sum(wait <= SERVICE_TARGET_MINUTES for wait in waits) / len(waits) if waits else None
                ),
                "matchedPayments": check.get("count", 0),
                "registerMaeMinutes": check.get("calibratedMaeMinutes"),
                "registerBiasMinutes": check.get("calibratedBiasMinutes"),
                "extraStaffMinutes": extra_staff_minutes(rows, usual, opening, cutoff),
                "staffingSource": source,
                "partialDay": day == today and cutoff < closing,
            }
        )
    return {
        "mode": mode,
        "waitAlertMinutes": profile.waitAlertMinutes,
        "serviceTargetMinutes": SERVICE_TARGET_MINUTES,
        "serviceTargetShare": SERVICE_TARGET_SHARE,
        "days": result,
    }
