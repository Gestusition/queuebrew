"""Today's plan at a glance and the actions it calls for, for the dashboard and the staff console.

The estimate says how long the line is; this module turns it and the day's shift plan into what
people should do: the staffing in force now, the next change and when it comes, how today's
entries compare with what the plan expected, and short actions (staff a change that is coming,
add a person where the line is slowest when the wait is long, watch a day busier or a line slower
than planned, check the door counter when far fewer people come in than expected).
"""

import datetime as dt

from cafeteria import Profile, minutes_of
from shifts import staff_now
from staffing import cached_suggestion, needed_now, resolved_plan
from wait_model import CLOSE_MINUTE, split_serving

UPCOMING_MINUTES = 15
BUSIER_SHARE = 1.2
QUIET_SHARE = 0.2
MIN_EXPECTED_SO_FAR = 30
SLOWER_PACE = 0.85


def clock_text(minute: float) -> str:
    return f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"


def slowest_station(staff: dict[str, int], seconds: list[float]) -> str:
    """The station whose step passes the fewest people per minute with the staff now."""
    soup, main = split_serving(staff["serving"], seconds[0], seconds[1])
    rates = {"serving": min(soup / seconds[0], main / seconds[1]), "payment": staff["payment"] / seconds[2]}
    return min(rates, key=rates.get)


def plan_overview(
    profile: Profile,
    mode: str,
    today,
    rows: list[dict],
    source: str,
    entry_minutes: list[float],
    now_minute: float,
    estimate: dict,
) -> dict:
    usual = profile.usual_staff()
    suggestion = cached_suggestion(mode, profile, today)
    now_staff = staff_now(rows, usual, now_minute)
    expected_so_far = sum(
        slot["expectedEntries"]
        * min(max(now_minute - minutes_of(slot["start"]), 0), minutes_of(slot["end"]) - minutes_of(slot["start"]))
        / (minutes_of(slot["end"]) - minutes_of(slot["start"]))
        for slot in suggestion["slots"]
    )

    # The day to staff: today while it still has service, else the next day measurements can plan.
    focus, focus_suggestion, focus_rows, focus_source = today, suggestion, rows, source
    if now_minute >= CLOSE_MINUTE or not suggestion["measured"]:
        for offset in range(1, 8):
            day = today + dt.timedelta(days=offset)
            upcoming = cached_suggestion(mode, profile, day)
            if upcoming["measured"]:
                focus, focus_suggestion = day, upcoming
                focus_rows, focus_source = resolved_plan(mode, day)
                break
    is_today = focus == today
    slots = []
    for slot in focus_suggestion["slots"]:
        start, end = minutes_of(slot["start"]), minutes_of(slot["end"])
        planned = staff_now(focus_rows, usual, start)
        slots.append(
            {
                "start": slot["start"],
                "end": slot["end"],
                # Staff the automatic plan suggests, and the staff of the plan in force.
                "suggestedServing": slot["serving"],
                "suggestedPayment": slot["payment"],
                # How the suggested counter staff split between soup and side dish, and main dish.
                "soup": slot["soup"],
                "main": slot["main"],
                "serving": planned["serving"],
                "payment": planned["payment"],
                "expectedEntries": slot["expectedEntries"],
                "entries": sum(1 for minute in entry_minutes if start <= minute < end)
                if is_today and now_minute >= start
                else None,
                "suggestedWaitMinutes": slot["p90WaitMinutes"],
                "current": is_today and start <= now_minute < end,
            }
        )
    # Staff needed now comes from today's measured entries only.
    seconds = profile.service_seconds()
    if estimate.get("paceFactor"):
        seconds = [value / estimate["paceFactor"] for value in seconds]
    needed = needed_now(profile, mode, today, entry_minutes, now_minute, rows, seconds)
    changes = sorted({minutes_of(row[key]) for row in rows for key in ("start", "end")})
    following = next(
        (minute for minute in changes if minute > now_minute and staff_now(rows, usual, minute) != now_staff), None
    )
    next_change = None
    if following is not None:
        staff = staff_now(rows, usual, following)
        next_change = {"at": clock_text(following), "inMinutes": round(following - now_minute), **staff}
    entries_so_far = sum(1 for minute in entry_minutes if minute <= now_minute)

    actions = []
    if needed and (needed["serving"] > now_staff["serving"] or needed["payment"] > now_staff["payment"]):
        actions.append(
            {
                "kind": "addNow",
                "serving": needed["serving"],
                "payment": needed["payment"],
                "fromServing": now_staff["serving"],
                "fromPayment": now_staff["payment"],
                "ratePerMinute": needed["ratePerMinute"],
            }
        )
    if estimate.get("longWait"):
        actions.append(
            {
                "kind": "longWait",
                "waitMinutes": estimate["waitMinutes"],
                "station": slowest_station(now_staff, profile.service_seconds()),
            }
        )
    if next_change and next_change["inMinutes"] <= UPCOMING_MINUTES:
        actions.append(
            {"kind": "change", **next_change, "fromServing": now_staff["serving"], "fromPayment": now_staff["payment"]}
        )
    if expected_so_far >= MIN_EXPECTED_SO_FAR and entries_so_far >= BUSIER_SHARE * expected_so_far:
        actions.append(
            {
                "kind": "busier",
                "percent": round((entries_so_far / expected_so_far - 1) * 100),
                "entries": entries_so_far,
                "expected": round(expected_so_far),
            }
        )
    elif expected_so_far >= MIN_EXPECTED_SO_FAR and entries_so_far <= QUIET_SHARE * expected_so_far:
        # Far fewer entries than any normal day: most likely the door counter is not reporting.
        actions.append({"kind": "quiet", "entries": entries_so_far, "expected": round(expected_so_far)})
    if estimate.get("paceFactor") is not None and estimate["paceFactor"] <= SLOWER_PACE:
        actions.append({"kind": "slower", "percent": round((1 - estimate["paceFactor"]) * 100)})
    short = next(
        (
            slot
            for slot in slots
            if (not is_today or minutes_of(slot["end"]) > now_minute)
            and (slot["serving"] < slot["suggestedServing"] or slot["payment"] < slot["suggestedPayment"])
        ),
        None,
    )
    if short:
        # A plan saved by hand with fewer people than the suggestion for a half-hour still to come.
        actions.append({"kind": "understaffed", "date": focus.isoformat(), "isToday": is_today, **short})
    if not is_today and focus_suggestion["measured"]:
        # After closing, or on a day without service, the next measured day is what to prepare.
        actions.append(
            {
                "kind": "nextDay",
                "date": focus.isoformat(),
                "expectedCustomers": focus_suggestion["expectedCustomers"],
                "source": focus_source,
                "rows": focus_rows,
            }
        )
    return {
        "plan": {
            "date": focus.isoformat(),
            "isToday": is_today,
            "source": focus_source,
            "needed": needed,
            "expectedCustomers": focus_suggestion["expectedCustomers"],
            "measured": focus_suggestion["measured"],
            "customersFrom": focus_suggestion["customersFrom"],
            "expectedToday": suggestion["expectedCustomers"],
            "expectedSoFar": round(expected_so_far),
            "entriesSoFar": entries_so_far,
            "now": now_staff,
            "next": next_change,
            "slots": slots,
        },
        "actions": actions,
    }
