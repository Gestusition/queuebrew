"""Shared staffing and wait metrics for measured-day analytics."""

import numpy as np
from cafeteria import minutes_of


def extra_staff_minutes(rows, usual, start, end):
    """Integrate positive staffing above the usual level across the given interval."""
    return round(
        sum(
            max(0, row["staff"] - usual[row["station"]])
            * max(0, min(end, minutes_of(row["end"])) - max(start, minutes_of(row["start"])))
            for row in rows
        ),
        2,
    )


def wait_metrics(waits, threshold):
    count = len(waits)
    if not count:
        return {
            "count": 0,
            "meanWaitMinutes": None,
            "highestWaitMinutes": None,
            "p90WaitMinutes": None,
            "shareOverAlert": None,
        }
    return {
        "count": count,
        "meanWaitMinutes": round(float(np.mean(waits)), 2),
        "highestWaitMinutes": round(float(np.max(waits)), 2),
        "p90WaitMinutes": round(float(np.quantile(waits, 0.9)), 2),
        "shareOverAlert": float(np.count_nonzero(np.asarray(waits) > threshold) / count),
    }
