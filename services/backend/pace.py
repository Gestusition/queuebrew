"""Today's pace of the serving line, fitted to register payments.

The wait model assumes each station works at the mean service times measured on 27 Nov 2026.
Real staff are faster or slower from day to day, and that is the largest source of error. Each
"Payment done" press shows when someone left the line, so the cumulative payments of the day
are compared with the fluid queue's departures run at a range of pace factors (1.2 = 20%
faster than measured), and the best factor scales the service times before the model runs.

Not every entrant shows up as a payment: presses are missed, and some people enter without
queueing. Both lower payments by a steady share, the pay ratio, which cannot be told apart from
a slow line while the line is busy. It is therefore taken from earlier service days, where the
line has emptied by closing time: paid people divided by door entries. Scaling the fluid queue's
capacity by that pace on all entries gives the same waits as removing the non-queuers, so both
causes are covered.

On 24 simulated days per case (virtual circuit, true waits known), the mean absolute error was:
staff at the measured pace 0.45 min without and 0.49 with calibration; staff 25% slower 13.3 and
3.2; 15% faster 4.0 and 0.4; 10% of entrants not queueing 2.7 and 1.4; 5% of presses missed 0.45
and 1.05. A dead band keeps factors within 6% of 1 at the measured pace.

On the first day there is no earlier pay ratio, so `fit_rhythm` reads the pace from the time between
presses while the line is busy. On 12 other simulated days per case, usual staff all day, the error
without and with it was, for 11:30 to 15:00 and for 09:00 to 18:00: measured pace 1.3 to 1.3 and 0.8
to 1.4; staff 25% slower 23.5 to 12.3 and 20.1 to 1.9; 15% faster 8.7 to 1.1 and 7.0 to 0.7; 5% of
presses missed 1.3 to 1.6 and 0.8 to 2.1; 20% missed 1.3 to 9.0 and 0.8 to 11.1. It does not correct
for people who enter without queueing (7.7 and 7.7 with 10% of them).
"""

import numpy as np
from wait_model import Window, staff_at

PACE_GRID = np.round(np.arange(0.5, 1.81, 0.02), 3)
PENALTY = 0.5
HALF_LIFE_MINUTES = 40.0
DEAD_BAND = 0.06
STEP_MINUTES = 0.1
MIN_PAID_TODAY = 20
MAX_PRESS_GAP_MINUTES = 10.0
# First day (`fit_rhythm`): gaps between presses needed while the line is busy, and the longest
# one counted, relative to the median. A missed press leaves a gap about twice as long.
MIN_BUSY_GAPS = 15
FIT_ROUNDS = 4
LONGEST_GAP = 2.5
# Earlier service days used for the pay ratio, and what makes a day count.
PAY_RATIO_DAYS = 10
MIN_DAY_ENTRIES = 50
MIN_DAY_PAID = 20


def pay_ratio(days: list[tuple[int, int]]) -> float | None:
    """Median paid/entries over the latest earlier days, from `(entries, paid)` per day, oldest first."""
    ratios = [paid / entries for entries, paid in days if entries >= MIN_DAY_ENTRIES and paid >= MIN_DAY_PAID]
    if not ratios:
        return None
    return float(np.clip(np.median(ratios[-PAY_RATIO_DAYS:]), 0.5, 1.05))


def departures(entries: np.ndarray, sched: dict, mean_service_minutes: np.ndarray, until: float) -> np.ndarray:
    """Last-station fluid departures for every pace factor (rows) on a 0.1-minute grid from opening."""
    steps = int(until / STEP_MINUTES) + 2
    grid = np.arange(steps) * STEP_MINUTES
    arrived = np.searchsorted(entries, grid, side="right").astype(float)
    staff = np.ones((3, steps))
    for station in range(3):
        # Later rows override earlier ones, as in wait_model.staff_at.
        for start, end, count in sched.get(station, []):
            staff[station][(grid >= start) & (grid < end)] = count
    # Customers each station can pass per step, for every pace factor: (station, step, factor).
    capacity = (staff / mean_service_minutes[:, None] * STEP_MINUTES)[:, :, None] * PACE_GRID[None, None, :]
    soup, main, payment = (np.zeros(len(PACE_GRID)) for _ in range(3))
    out = np.zeros((len(PACE_GRID), steps))
    for step in range(1, steps):
        soup = np.minimum(arrived[step], soup + capacity[0, step - 1])
        main = np.minimum(soup, main + capacity[1, step - 1])
        payment = np.minimum(main, payment + capacity[2, step - 1])
        out[:, step] = payment
    return out


def fit_rhythm(
    entry_minutes: list[float],
    paid_minutes: list[float],
    sched: dict,
    mean_service_seconds: list[float],
    now_minute: float,
    window: Window,
    walk_minutes: float = 0.0,
) -> float | None:
    """Pace factor from the time between presses while the line is busy, or None without enough of them.

    For the first day, when no earlier day gives a pay ratio. With people waiting, presses follow
    each other at the speed of the slowest step, whatever share of entrants pays and whenever the
    presses started; comparing totals instead would take every missed press for a slower line.
    """
    paid = np.sort(np.asarray([minute for minute in paid_minutes if minute <= now_minute], dtype=float))
    if len(paid) < MIN_PAID_TODAY or now_minute - paid[-1] > MAX_PRESS_GAP_MINUTES:
        return None
    # A group pays with one press, so the gap before it is shared by its people.
    presses, people = np.unique(paid - window.open, return_counts=True)
    ends, gaps, people = presses[1:], np.diff(presses) / people[1:], people[1:]
    means = np.asarray(mean_service_seconds, float) / 60
    entries = np.sort(np.maximum(np.asarray([m for m in entry_minutes if m <= now_minute], float) - window.open, 0))
    curves = departures(entries, sched, means, now_minute - window.open)
    delay = means.sum() + walk_minutes

    def at(minutes: np.ndarray) -> np.ndarray:
        return np.clip(((minutes - delay) / STEP_MINUTES).astype(int), 0, curves.shape[1] - 2)

    # People per minute the slowest step passes at the measured pace, when each gap ended.
    capacity = np.array(
        [min(staff_at(sched, station, max(0.0, end - delay)) / means[station] for station in range(3)) for end in ends]
    )
    recent = np.exp(-(now_minute - window.open - ends) / HALF_LIFE_MINUTES) * people
    pace = 1.0
    for _ in range(FIT_ROUNDS):
        # Keep the gaps during which the fluid queue at this pace passes people at full speed.
        passed = np.diff(curves[int(np.abs(PACE_GRID - pace).argmin())]) / STEP_MINUTES
        full = 0.98 * pace * capacity
        busy = (passed[at(ends)] >= full) & (passed[at(presses[:-1])] >= full)
        relative = (gaps * capacity)[busy]
        if len(relative) < MIN_BUSY_GAPS:
            return None
        kept = relative <= LONGEST_GAP * np.median(relative)
        pace = float(np.clip(1 / np.average(relative[kept], weights=recent[busy][kept]), PACE_GRID[0], PACE_GRID[-1]))
    pace = round(pace, 2)
    return 1.0 if abs(pace - 1) < DEAD_BAND else pace


def fit(
    entry_minutes: list[float],
    paid_minutes: list[float],
    sched: dict,
    mean_service_seconds: list[float],
    now_minute: float,
    ratio: float,
    window: Window,
    walk_minutes: float = 0.0,
) -> float | None:
    """Pace factor that best matches today's payments up to `now_minute`, or None without enough presses.

    `entry_minutes` and `paid_minutes` (one per paying person) are minutes after local midnight.
    """
    paid = np.sort(np.asarray([minute for minute in paid_minutes if minute <= now_minute], dtype=float))
    if len(paid) < MIN_PAID_TODAY or now_minute - paid[-1] > MAX_PRESS_GAP_MINUTES:
        return None
    # A payment comes one walk and one service time after the door entry's fluid departure.
    service = sum(mean_service_seconds) / 60 + walk_minutes
    samples = np.arange(max(1.0, service), now_minute - window.open, 1.0)
    if len(samples) < 10:
        return None
    entries = np.sort(np.maximum(np.asarray([m for m in entry_minutes if m <= now_minute], float) - window.open, 0))
    curves = departures(entries, sched, np.asarray(mean_service_seconds, float) / 60, now_minute - window.open)
    observed = np.searchsorted(paid - window.open, samples, side="right").astype(float)
    index = np.clip(((samples - service) / STEP_MINUTES).astype(int), 0, curves.shape[1] - 1)
    expected = ratio * curves[:, index]
    weights = np.exp(-(now_minute - window.open - samples) / HALF_LIFE_MINUTES)
    score = ((observed - expected) ** 2 * weights).sum(1) / weights.sum() + PENALTY * ((PACE_GRID - 1) / 0.1) ** 2
    pace = float(PACE_GRID[int(np.argmin(score))])
    return 1.0 if abs(pace - 1) < DEAD_BAND else pace
