"""Shift plans: stored plans, and the staff the measurements say are needed.

A plan lists changes to the usual staff of the serving counter and the register for one service
date. An admin can save one by hand. With automatic staffing on (the default), a date without a
saved plan gets one the first time it is needed: for each half-hour, the fewest people at the
counter and the register (never fewer than the usual staff) whose estimated wait stays under the
profile's long wait alert for the customers expected then. Only measured door entries count:
the expected customers are the median of earlier measured days of the same weekday (or of all
measured days), and their spread over the day comes from those days. Until the door counter has
recorded a service day there is no automatic plan, and the usual staff apply.

During service, `needed_now` works from today's measurements alone: the entries counted in the
last 15 minutes, carried 30 minutes ahead, decide how many people the next half hour needs.

Automatic plans are stored with source 'auto', so a day keeps the same plan once it starts.
Saving the profile drops automatic plans from today on, and they are generated again.
"""

import datetime as dt
import json
from collections import defaultdict
from statistics import median
from threading import Lock

import actual_staffing
import clock
import datamode
import numpy as np
import wait_model
from cafeteria import WEEKDAYS, Profile, get_profile, minutes_of
from database import connection, utc_now

SLOT_MINUTES = 30
MAX_STAFF = {"serving": 6, "payment": 3}
# Earlier days that count for the expected customers, and what makes a day count.
WEEKDAY_HISTORY_DAYS = 56
MIN_DAY_ENTRIES = 50
# Live need: the window that sets the entry rate, how far ahead it looks, and when to start.
LIVE_RATE_MINUTES = 15
LIVE_HORIZON_MINUTES = 30
LIVE_MIN_ENTRIES = 10
LIVE_SAMPLES = 4
# Dropping below the usual staff (e.g. 1/1) is only suggested when the line is genuinely quiet.
QUIET_MAX_RATE_PER_MINUTE = 0.5
QUIET_MAX_WAIT_MINUTES = 1.5
# Random days planned against, and the share of their customers in each half-hour that must
# stay under the long wait alert.
PLANNING_DAYS = 8
COVERED_SHARE = 0.9


def stored_plan(db, mode: str, day: dt.date):
    return db.execute(
        "SELECT plan, source, updated_at, updated_by FROM shift_plans WHERE service_date = ? AND mode = ?",
        (day.isoformat(), mode),
    ).fetchone()


def store_plan(mode: str, day: dt.date, rows: list[dict], source: str, updated_by: str | None) -> None:
    with connection() as db:
        db.execute(
            """INSERT INTO shift_plans (service_date, mode, plan, source, updated_at, updated_by)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(service_date, mode) DO UPDATE SET plan = excluded.plan, source = excluded.source,
                 updated_at = excluded.updated_at, updated_by = excluded.updated_by""",
            (day.isoformat(), mode, json.dumps(rows), source, utc_now(), updated_by),
        )


def forget_automatic_plans(from_day: dt.date) -> None:
    """Drop automatic plans from `from_day` on, in both modes, so they follow a changed profile."""
    with connection() as db:
        db.execute("DELETE FROM shift_plans WHERE source = 'auto' AND service_date >= ?", (from_day.isoformat(),))


def entries_by_day(mode: str, profile: Profile, day: dt.date) -> dict[dt.date, list[float]]:
    """Door entry minutes (after local midnight) of each earlier day in the history window."""
    zone = profile.zone
    midnight = dt.datetime(day.year, day.month, day.day, tzinfo=zone)
    with connection() as db:
        rows = db.execute(
            """SELECT recorded_at, arrivals FROM observations
               WHERE source = ? AND arrivals > 0 AND recorded_at >= ? AND recorded_at < ?""",
            (
                datamode.SOURCES[mode],
                clock.iso(midnight - dt.timedelta(days=WEEKDAY_HISTORY_DAYS)),
                clock.iso(midnight),
            ),
        ).fetchall()
    days: dict[dt.date, list[float]] = defaultdict(list)
    for row in rows:
        local = dt.datetime.fromisoformat(row["recorded_at"]).astimezone(zone)
        days[local.date()].extend([local.hour * 60 + local.minute + local.second / 60] * int(row["arrivals"]))
    return {key: value for key, value in days.items() if len(value) >= MIN_DAY_ENTRIES}


def expected_customers(mode: str, profile: Profile, day: dt.date) -> dict | None:
    """Customers expected on `day` and their share per half-hour, from measured days only; None without."""
    history = entries_by_day(mode, profile, day)
    same_weekday = [entries for earlier, entries in history.items() if earlier.weekday() == day.weekday()]
    if not history or (not same_weekday and profile.dailyCustomers[WEEKDAYS[day.weekday()]] == 0):
        return None
    basis = same_weekday or list(history.values())
    counts = np.zeros(len(slots(profile)))
    for entries in basis:
        for minute in entries:
            for index, (start, end) in enumerate(slots(profile)):
                if start <= minute < end:
                    counts[index] += 1
    shares = counts / counts.sum() if counts.sum() else np.full(len(counts), 1 / len(counts))
    return {
        "customers": round(median(len(entries) for entries in basis)),
        "customersFrom": len(basis),
        "sameWeekday": bool(same_weekday),
        "intervals": [(start, end, float(share)) for (start, end), share in zip(slots(profile), shares, strict=True)],
    }


def expected_days(expected: dict, day: dt.date) -> list[list[float]]:
    """Random days of entry minutes (Poisson within each interval) that follow the expected customers.

    Evenly spaced entries understate queues: in the virtual circuit they left 37% of Monday's
    12:30 customers over a 10-minute alert. Planning against several random days, seeded by the
    date so a day's plan is reproducible, keeps the staff for the bursts that real arrivals bring.
    """
    generator = np.random.default_rng(day.toordinal())
    days = []
    for _ in range(PLANNING_DAYS):
        entries: list[float] = []
        for start, end, share in expected["intervals"]:
            count = generator.poisson(expected["customers"] * share)
            entries.extend(generator.uniform(start, end, count).tolist())
        days.append(sorted(entries))
    return days


def slots(profile: Profile) -> list[tuple[int, int]]:
    start = max(minutes_of(profile.openTime), wait_model.OPEN_MINUTE)
    end = min(minutes_of(profile.closeTime), wait_model.CLOSE_MINUTE)
    return [(minute, min(minute + SLOT_MINUTES, end)) for minute in range(start, end, SLOT_MINUTES)]


def clock_text(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def plan_rows(choices: list[tuple[tuple[int, int], dict[str, int]]], usual: dict[str, int]) -> list[dict]:
    """Slot staffing -> plan rows for the times a station differs from its usual staff."""
    rows = []
    for station in ("serving", "payment"):
        for (start, end), staff in choices:
            if staff[station] == usual[station]:
                continue
            last = rows[-1] if rows else None
            if (
                last
                and last["station"] == station
                and last["staff"] == staff[station]
                and last["end"] == clock_text(start)
            ):
                last["end"] = clock_text(end)
            else:
                rows.append(
                    {"station": station, "start": clock_text(start), "end": clock_text(end), "staff": staff[station]}
                )
    return rows


def suggest(mode: str, profile: Profile, day: dt.date) -> dict:
    """The automatic plan for `day`, with the expected entries and the 90th percentile wait per half-hour."""
    expected = expected_customers(mode, profile, day)
    if expected is None:
        return {
            "measured": False,
            "rows": [],
            "slots": [],
            "targetMinutes": profile.waitAlertMinutes,
            "expectedCustomers": None,
            "customersFrom": 0,
            "sameWeekday": False,
        }
    days = expected_days(expected, day)
    means = profile.service_seconds()
    usual = profile.usual_staff()
    target = profile.waitAlertMinutes
    candidates = sorted(
        (
            {"serving": serving, "payment": payment}
            for serving in range(usual["serving"], MAX_STAFF["serving"] + 1)
            for payment in range(usual["payment"], MAX_STAFF["payment"] + 1)
        ),
        key=lambda staff: (staff["serving"] + staff["payment"], -staff["serving"]),
    )
    choices: list[tuple[tuple[int, int], dict[str, int]]] = []
    report = []
    for start, end in slots(profile):
        inside = [[index for index, minute in enumerate(entries) if start <= minute < end] for entries in days]
        best = None
        for staff in candidates:
            sched = wait_model.schedule(plan_rows([*choices, ((start, end), staff)], usual), usual, means)
            waits = np.concatenate(
                [
                    wait_model.estimates_for_entries(entries[: indexes[-1] + 1], sched, means)[indexes]
                    for entries, indexes in zip(days, inside, strict=True)
                    if indexes
                ]
                or [np.zeros(1)]
            )
            # The wait that COVERED_SHARE of this half-hour's customers stay under.
            worst = float(np.quantile(waits, COVERED_SHARE))
            if best is None or worst < best[1]:
                best = (staff, worst)
            if worst < target:
                best = (staff, worst)
                break
        staff, worst = best
        choices.append(((start, end), staff))
        soup, main = wait_model.split_serving(staff["serving"], means[0], means[1])
        report.append(
            {
                "start": clock_text(start),
                "end": clock_text(end),
                "serving": staff["serving"],
                "payment": staff["payment"],
                "soup": soup if staff["serving"] > 1 else None,
                "main": main if staff["serving"] > 1 else None,
                "expectedEntries": round(sum(len(indexes) for indexes in inside) / len(days)),
                "p90WaitMinutes": round(worst, 1),
                "meetsTarget": worst < target,
            }
        )
    return {
        "measured": True,
        "rows": plan_rows(choices, usual),
        "slots": report,
        "targetMinutes": target,
        "expectedCustomers": expected["customers"],
        "customersFrom": expected["customersFrom"],
        "sameWeekday": expected["sameWeekday"],
    }


_suggestions: dict = {}
_suggestion_lock = Lock()


def cached_suggestion(mode: str, profile: Profile, day: dt.date) -> dict:
    """`suggest`, kept per date and profile; earlier days' entries do not change during a day."""
    key = (mode, day, profile.model_dump_json(), clock.now().astimezone(profile.zone).date())
    cached = _suggestions.get(key)
    if cached is not None:
        return cached
    with _suggestion_lock:
        cached = _suggestions.get(key)
        if cached is not None:
            return cached
        result = suggest(mode, profile, day)
        if len(_suggestions) > 64:
            _suggestions.clear()
        _suggestions[key] = result
        return result


def planned_schedule(mode: str, day: dt.date, generate: bool = True) -> tuple[list[dict], str]:
    """The planned schedule for `day` and its source: 'manual', 'auto', or 'usual'.

    With automatic staffing on and `generate`, a day without a stored plan gets the automatic
    plan, which is stored so the day keeps it. Past days are never planned after the fact.
    """
    with connection() as db:
        saved = stored_plan(db, mode, day)
    if saved is not None:
        return json.loads(saved["plan"]), saved["source"]
    profile = get_profile()
    today = clock.now().astimezone(profile.zone).date()
    if not (profile.autoStaffing and generate and day >= today):
        return [], "usual"
    suggestion = cached_suggestion(mode, profile, day)
    if not suggestion["measured"]:
        return [], "usual"
    store_plan(mode, day, suggestion["rows"], "auto", None)
    return suggestion["rows"], "auto"


def resolved_plan(mode: str, day: dt.date, generate: bool = True) -> tuple[list[dict], str]:
    """Use actual counts in recorded intervals, then the manual, automatic, or usual staffing."""
    planned, source = planned_schedule(mode, day, generate)
    with connection() as db:
        changes = actual_staffing.stored_changes(db, mode, day)
    if not changes:
        return planned, source
    return actual_staffing.overlay(planned, actual_staffing.intervals(changes)), "actual"


_needs: dict = {}


def needed_now(
    profile: Profile,
    mode: str,
    day: dt.date,
    entry_minutes: list[float],
    now_minute: float,
    rows: list[dict],
    means: list[float],
) -> dict | None:
    """Staff the next half hour needs, from today's measured entries; None before there are enough.

    The entry rate of the last 15 minutes is carried 30 minutes ahead (random arrivals, a few
    samples), and the fewest people at the counter and the register that keep 90% of those
    entrants, and anyone entering now, under the long wait alert are returned.
    """
    past = sorted(minute for minute in entry_minutes if minute <= now_minute)
    if not wait_model.OPEN_MINUTE <= now_minute < wait_model.CLOSE_MINUTE or len(past) < LIVE_MIN_ENTRIES:
        return None
    usual = profile.usual_staff()
    key = (mode, day, len(past), int(now_minute // 2), str(rows), tuple(means), str(usual), profile.waitAlertMinutes)
    if key in _needs:
        return _needs[key]
    recent = sum(1 for minute in past if minute > now_minute - LIVE_RATE_MINUTES)
    rate = recent / LIVE_RATE_MINUTES
    horizon = min(now_minute + LIVE_HORIZON_MINUTES, wait_model.CLOSE_MINUTE)
    generator = np.random.default_rng(int(now_minute * 60))
    samples = [
        [
            now_minute,
            *sorted(generator.uniform(now_minute, horizon, generator.poisson(rate * (horizon - now_minute))).tolist()),
        ]
        for _ in range(LIVE_SAMPLES)
    ]
    target = profile.waitAlertMinutes
    allow_quiet = rate <= QUIET_MAX_RATE_PER_MINUTE
    min_serving = 1 if allow_quiet else usual["serving"]
    min_payment = 1 if allow_quiet else usual["payment"]
    result = None
    for staff in sorted(
        (
            {"serving": serving, "payment": payment}
            for serving in range(min_serving, MAX_STAFF["serving"] + 1)
            for payment in range(min_payment, MAX_STAFF["payment"] + 1)
        ),
        key=lambda staff: (staff["serving"] + staff["payment"], -staff["serving"]),
    ):
        override = [
            {
                "station": station,
                "start": clock_text(int(now_minute)),
                "end": clock_text(int(horizon) + 1),
                "staff": count,
            }
            for station, count in staff.items()
        ]
        sched = wait_model.schedule([*rows, *override], usual, means)
        waits = np.concatenate(
            [wait_model.estimates_for_entries([*past, *future], sched, means)[len(past) :] for future in samples]
        )
        worst = float(np.quantile(waits, COVERED_SHARE))
        below_usual = staff["serving"] < usual["serving"] or staff["payment"] < usual["payment"]
        limit = min(target, QUIET_MAX_WAIT_MINUTES) if below_usual else target
        result = {
            **staff,
            "ratePerMinute": round(rate, 1),
            "p90WaitMinutes": round(worst, 1),
            "meetsTarget": worst < limit,
        }
        if worst < limit:
            break
    if len(_needs) > 64:
        _needs.clear()
    _needs[key] = result
    return result


_measured: dict = {}


def measured_values(mode: str, profile: Profile, today: dt.date) -> dict:
    """Expected customers per weekday and arrival shares per profile interval, from measured days."""
    key = (mode, today, profile.timezone, str(profile.arrivalIntervals))
    if key in _measured:
        return _measured[key]
    history = entries_by_day(mode, profile, today)
    daily: dict[str, int] = {}
    days_per_weekday: dict[str, int] = {}
    for index, weekday in enumerate(WEEKDAYS):
        counts = [len(entries) for day, entries in history.items() if day.weekday() == index]
        if counts:
            daily[weekday] = round(median(counts))
            days_per_weekday[weekday] = len(counts)
    intervals = [(minutes_of(item.start), minutes_of(item.end)) for item in profile.arrivalIntervals]
    counts = [
        sum(1 for entries in history.values() for minute in entries if start <= minute < end)
        for start, end in intervals
    ]
    total = sum(counts)
    result = {
        "days": len(history),
        "dailyCustomers": daily,
        "daysPerWeekday": days_per_weekday,
        # Percent of measured entries in each arrival interval of the profile.
        "arrivalShares": [round(100 * count / total, 1) for count in counts] if total else None,
    }
    if len(_measured) > 16:
        _measured.clear()
    _measured[key] = result
    return result


def effective_profile(mode: str, profile: Profile) -> tuple[Profile, dict]:
    """The profile with measured values in place of the expected customers and arrival pattern, where on."""
    measured = measured_values(mode, profile, clock.now().astimezone(profile.zone).date())
    update = {}
    if profile.autoDailyCustomers and measured["dailyCustomers"]:
        update["dailyCustomers"] = {**profile.dailyCustomers, **measured["dailyCustomers"]}
    if profile.autoArrivalPattern and measured["arrivalShares"]:
        update["arrivalIntervals"] = [
            item.model_copy(update={"weight": share})
            for item, share in zip(profile.arrivalIntervals, measured["arrivalShares"], strict=True)
        ]
    return profile.model_copy(update=update), measured
