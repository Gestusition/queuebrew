"""Live wait estimates and their check against waits measured at the register.

The estimate for "someone entering now" uses today's door entries of the active data mode, the
day's shift plan, and the station service times in the cafeteria profile (wait_model.py). Once
the register has enough Payment done presses, today's pace of the line is fitted to them
(pace.py) and scales the service times first. The register check compares the estimate each
matched customer would have got at the door, with and without that calibration, with the wait
measured from register payments (payments.matched_waits).
"""

from collections import defaultdict
from datetime import date, datetime, timedelta
from threading import Lock

import clock
import datamode
import numpy as np
import pace
import wait_model
from cafeteria import get_profile
from config import HISTORY_DAYS
from database import connection
from overview import plan_overview
from payments import matched_waits
from shifts import day_start, staff_now
from staffing import resolved_plan
from wait_model import ModelLoadError, Window

CLOSED_MESSAGE = "Estimates cover the service hours in Settings, {open} to {close}."
FIRST_DAY = "First day: the pace comes from the time between Payment done presses while the line is busy."
NO_BUSY = "Pace calibration starts after 20 Payment done presses today, once the line has been busy for a while."
NO_FIT = "Pace calibration needs 20 Payment done presses today, the latest within the last 10 minutes."
REFIT_MINUTES = 15

_lock = Lock()
_pace_cache: dict = {}
_totals_cache: dict = {}
_day_cache: dict = {}


def local_minutes(moment: datetime, zone) -> float:
    local = moment.astimezone(zone)
    return local.hour * 60 + local.minute + local.second / 60 + local.microsecond / 6e7


def entry_times(db, source: str, start: datetime, end: datetime) -> list[datetime]:
    """Door entries between `start` and `end`, one per person, in time order."""
    rows = db.execute(
        """SELECT recorded_at, arrivals FROM observations
           WHERE source = ? AND arrivals > 0 AND recorded_at >= ? AND recorded_at <= ?
           ORDER BY recorded_at, id""",
        (source, clock.iso(start), clock.iso(end)),
    ).fetchall()
    return [datetime.fromisoformat(row["recorded_at"]) for row in rows for _ in range(int(row["arrivals"]))]


def paid_times(db, mode: str, start: datetime, end: datetime) -> list[datetime]:
    """Register payments between `start` and `end`, one per paying person, in time order."""
    rows = db.execute(
        """SELECT paid_at, party_size FROM payments
           WHERE mode = ? AND paid_at >= ? AND paid_at <= ? ORDER BY paid_at, id""",
        (mode, clock.iso(start), clock.iso(end)),
    ).fetchall()
    return [datetime.fromisoformat(row["paid_at"]) for row in rows for _ in range(int(row["party_size"]))]


def daily_totals(mode: str, zone, today: date) -> dict[date, tuple[int, int]]:
    """(door entries, paid people) per earlier local day, cached for the day."""
    key = (mode, today, str(zone))
    with _lock:
        if key in _totals_cache:
            return _totals_cache[key]
    midnight = datetime(today.year, today.month, today.day, tzinfo=zone)
    since, until = clock.iso(midnight - timedelta(days=HISTORY_DAYS + 10)), clock.iso(midnight)
    with connection() as db:
        entries = db.execute(
            """SELECT recorded_at, arrivals FROM observations
               WHERE source = ? AND arrivals > 0 AND recorded_at >= ? AND recorded_at < ?""",
            (datamode.SOURCES[mode], since, until),
        ).fetchall()
        payments = db.execute(
            "SELECT paid_at, party_size FROM payments WHERE mode = ? AND paid_at >= ? AND paid_at < ?",
            (mode, since, until),
        ).fetchall()
    counts: dict[date, list[int]] = defaultdict(lambda: [0, 0])
    for row in entries:
        counts[datetime.fromisoformat(row["recorded_at"]).astimezone(zone).date()][0] += int(row["arrivals"])
    for row in payments:
        counts[datetime.fromisoformat(row["paid_at"]).astimezone(zone).date()][1] += int(row["party_size"])
    totals = {day: (value[0], value[1]) for day, value in sorted(counts.items())}
    with _lock:
        _totals_cache.clear()
        _totals_cache[key] = totals
    return totals


def ratio_before(totals: dict[date, tuple[int, int]], day: date) -> float | None:
    return pace.pay_ratio([value for earlier, value in totals.items() if earlier < day])


def fit_pace(minutes, paid_minutes, sched, means, now_minute, ratio, window, walk_minutes) -> float | None:
    """Pace from today's payment totals, or from the rhythm of the presses while no pay ratio is known."""
    if ratio is None:
        return pace.fit_rhythm(minutes, paid_minutes, sched, means, now_minute, window, walk_minutes)
    return pace.fit(minutes, paid_minutes, sched, means, now_minute, ratio, window, walk_minutes)


def todays_pace(key: tuple, fit_args: tuple) -> float | None:
    """Pace factor for today, refitted at most every two minutes or when new data arrives."""
    with _lock:
        if key in _pace_cache:
            return _pace_cache[key]
    factor = fit_pace(*fit_args)
    with _lock:
        if len(_pace_cache) > 32:
            _pace_cache.clear()
        _pace_cache[key] = factor
    return factor


def current_estimate(now: datetime | None = None) -> dict:
    """Entry counts for today, the queueing estimate for someone entering at `now`, today's plan, and actions."""
    result, context = estimate_now(now)
    return {**result, **plan_overview(**context, estimate=result)}


def estimate_now(now: datetime | None) -> tuple[dict, dict]:
    profile = get_profile()
    zone = profile.zone
    mode = datamode.current_mode()
    now = now or clock.now()
    today = now.astimezone(zone).date()
    with connection() as db:
        entries = entry_times(db, datamode.SOURCES[mode], day_start(now), now)
        paid = paid_times(db, mode, day_start(now), now)
    rows, plan_source = resolved_plan(mode, today)
    minutes = [local_minutes(moment, zone) for moment in entries]
    paid_minutes = [local_minutes(moment, zone) for moment in paid]
    now_minute = local_minutes(now, zone)
    window = wait_model.service_window(profile)
    sched = wait_model.schedule(rows, profile.usual_staff(), profile.service_seconds(), window)
    result = {
        "status": "ready",
        "message": None,
        "entriesToday": len(minutes),
        "entriesLast15": sum(1 for minute in minutes if minute > now_minute - 15),
        "entriesLast30": sum(1 for minute in minutes if minute > now_minute - 30),
        "paidToday": len(paid_minutes),
        "waitMinutes": None,
        "throughMinutes": None,
        "fluidWaitMinutes": None,
        "waitAlertMinutes": profile.waitAlertMinutes,
        "longWait": False,
        "method": "model",
        "basis": "learned" if window.learned else "fluid",
        "paceFactor": None,
        "payRatio": None,
        "paceNote": None,
        "staff": staff_now(rows, profile.usual_staff(), now_minute),
        "staffSource": plan_source,
        "outOfRange": [],
    }
    context = {
        "profile": profile,
        "mode": mode,
        "today": today,
        "rows": rows,
        "source": plan_source,
        "entry_minutes": minutes,
        "now_minute": now_minute,
    }
    if not window.contains(now_minute):
        message = CLOSED_MESSAGE.format(open=profile.openTime, close=profile.closeTime)
        return {**result, "status": "closed", "message": message}, context
    means = profile.service_seconds()
    ratio = ratio_before(daily_totals(mode, zone, today), today)
    walk = profile.walkSeconds / 60
    key = (mode, today, len(minutes), len(paid_minutes), str(rows), tuple(means), str(profile.usual_staff()), walk)
    factor = todays_pace(
        (*key, window, None if ratio is None else round(ratio, 3), int(now_minute // 2)),
        (minutes, paid_minutes, sched, means, now_minute, ratio, window, walk),
    )
    result["payRatio"] = None if ratio is None else round(ratio, 3)
    if factor is None:
        result["paceNote"] = NO_BUSY if ratio is None else NO_FIT
    else:
        result.update(method="calibrated", paceFactor=factor, paceNote=FIRST_DAY if ratio is None else None)
        means = [seconds / factor for seconds in means]
    try:
        estimate = wait_model.estimate(now_minute, minutes, sched, means, window)
    except ModelLoadError as error:
        return {**result, "status": "unavailable", "message": str(error)}, context
    # Door to register for someone entering now: the walk to the line, queueing, and service at today's pace.
    through = round(estimate["waitMinutes"] + sum(means) / 60 + profile.walkSeconds / 60, 1)
    # The staff and admin pages show a long wait alert while the estimate is at or above the threshold.
    return {
        **result,
        **estimate,
        "throughMinutes": through,
        "longWait": estimate["waitMinutes"] >= profile.waitAlertMinutes,
    }, context


def day_estimates(
    minutes: list[float],
    paid_minutes: list[float],
    sched: dict,
    means: list[float],
    ratio: float | None,
    window: Window,
    walk_minutes: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Model and pace-calibrated estimates for every entry of one day, refitted every 15 minutes."""
    plain = wait_model.estimates_for_entries(minutes, sched, means, window)
    calibrated = plain.copy()
    if not len(plain):
        return plain, calibrated
    entries = np.asarray(minutes)
    for block in range(window.open, window.close, REFIT_MINUTES):
        selected = (entries >= block) & (entries < block + REFIT_MINUTES)
        if not selected.any():
            continue
        factor = fit_pace(minutes, paid_minutes, sched, means, block, ratio, window, walk_minutes)
        if factor is not None and factor != 1.0:
            scaled = [seconds / factor for seconds in means]
            calibrated[selected] = wait_model.estimates_for_entries(minutes, sched, scaled, window)[selected]
    return plain, calibrated


def summary(triples: list[tuple[float, float, float]]) -> dict:
    """Errors of (model, calibrated, measured) triples, in minutes; bias is estimate minus measured."""
    if not triples:
        return {
            "count": 0,
            "measuredMinutes": None,
            "estimateMinutes": None,
            "maeMinutes": None,
            "biasMinutes": None,
            "calibratedMinutes": None,
            "calibratedMaeMinutes": None,
            "calibratedBiasMinutes": None,
        }
    model, calibrated, measured = (np.array(column) for column in zip(*triples, strict=True))
    return {
        "count": len(triples),
        "measuredMinutes": round(float(np.mean(measured)), 2),
        "estimateMinutes": round(float(np.mean(model)), 2),
        "maeMinutes": round(float(np.mean(np.abs(model - measured))), 2),
        "biasMinutes": round(float(np.mean(model - measured)), 2),
        "calibratedMinutes": round(float(np.mean(calibrated)), 2),
        "calibratedMaeMinutes": round(float(np.mean(np.abs(calibrated - measured))), 2),
        "calibratedBiasMinutes": round(float(np.mean(calibrated - measured)), 2),
    }


def field_check() -> dict:
    """Estimates at the door, with and without pace calibration, against waits measured at the register."""
    profile = get_profile()
    zone = profile.zone
    mode = datamode.current_mode()
    now = clock.now()
    today = now.astimezone(zone).date()
    means = profile.service_seconds()
    window = wait_model.service_window(profile)
    usual = profile.usual_staff()
    service_minutes = sum(means) / 60
    walk_minutes = profile.walkSeconds / 60
    totals = daily_totals(mode, zone, today)
    with connection() as db:
        since = clock.iso(now - timedelta(days=HISTORY_DAYS))
        matched = matched_waits(db, mode, zone, since)
    days = [
        (day, entries, matches, paid, resolved_plan(mode, day, generate=False)[0])
        for day, entries, matches, paid in matched
    ]
    rows_out: list[tuple[float, float, float, float]] = []
    model_error = None
    for day, entries, matches, paid, rows in days:
        minutes = [local_minutes(moment, zone) for moment in entries]
        paid_minutes = [local_minutes(moment, zone) for moment in paid]
        ratio = ratio_before(totals, day)
        inputs = (len(minutes), len(paid_minutes), str(rows), tuple(means), str(usual), ratio, walk_minutes)
        key = (mode, day, window, *inputs)
        with _lock:
            cached = _day_cache.get(key)
        try:
            plain, calibrated = cached or day_estimates(
                minutes,
                paid_minutes,
                wait_model.schedule(rows, usual, means, window),
                means,
                ratio,
                window,
                walk_minutes,
            )
        except ModelLoadError as error:
            model_error = str(error)
            break
        if day < today:
            # A closed day's data no longer changes.
            with _lock:
                _day_cache[key] = (plain, calibrated)
        for index, wait in matches:
            if window.contains(minutes[index]):
                # Door to press includes the walk to the line and service; neither is queueing.
                measured = max(0.0, wait - service_minutes - walk_minutes)
                rows_out.append((minutes[index], float(plain[index]), float(calibrated[index]), measured))
    half_hours = []
    for start in range(window.open, window.close, 30):
        selected = [row[1:] for row in rows_out if start <= row[0] < start + 30]
        if selected:
            half_hours.append({"start": f"{start // 60:02d}:{start % 60:02d}", **summary(selected)})
    return {
        "mode": mode,
        "historyDays": HISTORY_DAYS,
        "days": len({day for day, _, matches, _, _ in days if matches}),
        "serviceMinutes": round(service_minutes, 2),
        "walkMinutes": round(walk_minutes, 2),
        "payRatio": ratio_before(totals, today),
        "overall": summary([row[1:] for row in rows_out]),
        "halfHours": half_hours,
        "simulationMaeMinutes": wait_model.SIMULATION_MAE_MINUTES,
        "modelError": model_error,
    }
