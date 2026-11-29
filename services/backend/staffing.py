"""Shift plans: stored plans, and the automatic plan that suggests the staff each day needs.

A plan lists changes to the usual staff of the serving counter and the register for one service
date. An admin can save one by hand. With automatic staffing on (the default), a date without a
saved plan gets one the first time it is needed: for each half-hour, the fewest people at the
counter and the register (never fewer than the usual staff) whose estimated wait stays under the
profile's long wait alert for the customers expected then. The expected customers come from the
door entries of earlier days once there are enough, otherwise from the cafeteria profile.

Automatic plans are stored with source 'auto', so a day keeps the same plan once it starts.
Saving the profile drops automatic plans from today on, and they are generated again.
"""

import datetime as dt
import json
from collections import defaultdict
from statistics import median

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
SHARE_HISTORY_DAYS = 30
MIN_DAY_ENTRIES = 50
MIN_SHARE_DAYS = 3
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


def expected_customers(mode: str, profile: Profile, day: dt.date) -> dict:
    """Customers expected on `day` and their share per arrival interval, learned when possible."""
    history = entries_by_day(mode, profile, day)
    weekday = WEEKDAYS[day.weekday()]
    same_weekday = [len(entries) for earlier, entries in history.items() if earlier.weekday() == day.weekday()]
    customers = round(median(same_weekday)) if same_weekday else profile.dailyCustomers[weekday]
    intervals = [(minutes_of(item.start), minutes_of(item.end)) for item in profile.arrivalIntervals]
    recent = [entries for earlier, entries in history.items() if (day - earlier).days <= SHARE_HISTORY_DAYS]
    if len(recent) >= MIN_SHARE_DAYS:
        counts = np.zeros(len(intervals))
        for entries in recent:
            for minute in entries:
                for index, (start, end) in enumerate(intervals):
                    if start <= minute < end:
                        counts[index] += 1
        shares = counts / counts.sum() if counts.sum() else None
    else:
        shares = None
    if shares is None:
        weights = np.array([item.weight for item in profile.arrivalIntervals], dtype=float)
        shares = weights / weights.sum()
    return {
        "customers": int(customers),
        "customersFrom": len(same_weekday),
        "sharesFrom": len(recent) if len(recent) >= MIN_SHARE_DAYS else 0,
        "intervals": [(start, end, float(share)) for (start, end), share in zip(intervals, shares, strict=True)],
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
        "rows": plan_rows(choices, usual),
        "slots": report,
        "targetMinutes": target,
        "expectedCustomers": expected["customers"],
        "customersFrom": expected["customersFrom"],
        "sharesFrom": expected["sharesFrom"],
    }


_suggestions: dict = {}


def cached_suggestion(mode: str, profile: Profile, day: dt.date) -> dict:
    """`suggest`, kept per date and profile; earlier days' entries do not change during a day."""
    key = (mode, day, profile.model_dump_json(), clock.now().astimezone(profile.zone).date())
    if key not in _suggestions:
        if len(_suggestions) > 64:
            _suggestions.clear()
        _suggestions[key] = suggest(mode, profile, day)
    return _suggestions[key]


def resolved_plan(mode: str, day: dt.date, generate: bool = True) -> tuple[list[dict], str]:
    """The plan in force on `day` and where it came from: 'manual', 'auto', or 'usual'.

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
    rows = cached_suggestion(mode, profile, day)["rows"]
    store_plan(mode, day, rows, "auto", None)
    return rows, "auto"
