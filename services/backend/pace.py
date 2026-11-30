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
"""

import numpy as np
from wait_model import OPEN_MINUTE

PACE_GRID = np.round(np.arange(0.5, 1.81, 0.02), 3)
PENALTY = 0.5
HALF_LIFE_MINUTES = 40.0
DEAD_BAND = 0.06
STEP_MINUTES = 0.1
MIN_PAID_TODAY = 20
MAX_PRESS_GAP_MINUTES = 10.0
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
    """Last-station fluid departures for every pace factor (rows) on a 0.1-minute grid from 11:30."""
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


def fit(
    entry_minutes: list[float],
    paid_minutes: list[float],
    sched: dict,
    mean_service_seconds: list[float],
    now_minute: float,
    ratio: float,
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
    samples = np.arange(max(1.0, service), now_minute - OPEN_MINUTE, 1.0)
    if len(samples) < 10:
        return None
    entries = np.sort(np.maximum(np.asarray([m for m in entry_minutes if m <= now_minute], float) - OPEN_MINUTE, 0))
    curves = departures(entries, sched, np.asarray(mean_service_seconds, float) / 60, now_minute - OPEN_MINUTE)
    observed = np.searchsorted(paid - OPEN_MINUTE, samples, side="right").astype(float)
    index = np.clip(((samples - service) / STEP_MINUTES).astype(int), 0, curves.shape[1] - 1)
    expected = ratio * curves[:, index]
    weights = np.exp(-(now_minute - OPEN_MINUTE - samples) / HALF_LIFE_MINUTES)
    score = ((observed - expected) ** 2 * weights).sum(1) / weights.sum() + PENALTY * ((PACE_GRID - 1) / 0.1) ** 2
    pace = float(PACE_GRID[int(np.argmin(score))])
    return 1.0 if abs(pace - 1) < DEAD_BAND else pace
