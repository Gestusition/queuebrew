"""Queueing-time estimate from door entries and the shift plan (Industrial Engineering model, version 2b).

The model answers "if I enter now, how many minutes will I queue?" for the serving line
soup and rice, main dish, payment. Service time is not included. Its inputs are the door
entries of the day (entry direction only), the shift plan, and the clock.

A deterministic fluid model passes the entries through the three stations at
`staff / mean service time`; gradient boosting trained on the IE simulation corrects that
estimate. `wait_model.joblib` and the feature definitions come unchanged from the hand-off
(`docs/wait-model.md`). Its accuracy figures describe agreement with the simulation, not the
field. The model only covers the simulated service window 11:30 to 15:00.
"""

import warnings
from pathlib import Path
from threading import Lock

import numpy as np

MODEL_PATH = Path(__file__).with_name("wait_model.joblib")
# The trained service window, in minutes after local midnight. Estimates outside it are refused.
OPEN_MINUTE, CLOSE_MINUTE = 690, 900
STATIONS = ("soup", "main", "payment")
STATION_LABELS = {"soup": "soup and rice", "main": "main dish", "payment": "payment"}
# Held-out simulated days, gradient boosting, one row per customer (IE outputs/metrics_overall.csv).
SIMULATION_MAE_MINUTES = 0.503
FLUID_STEP_MINUTES = 0.1
FLUID_HORIZON_MINUTES = 300.0

_lock = Lock()
_bundle: dict | None = None


class ModelLoadError(Exception):
    """The model file is missing, unreadable, or incomplete."""


def load_model() -> dict:
    global _bundle
    with _lock:
        if _bundle is not None:
            return _bundle
        try:
            import joblib

            bundle = joblib.load(MODEL_PATH)
        except Exception as error:
            raise ModelLoadError(f"Wait model could not be loaded from {MODEL_PATH.name}: {error}") from error
        if not {"model", "features", "training_bounds"} <= set(bundle):
            raise ModelLoadError("Wait model file is missing model, features, or training bounds")
        import sklearn

        if bundle.get("sklearn_version") not in (None, sklearn.__version__):
            print(
                f"Wait model was trained with scikit-learn {bundle['sklearn_version']}, running {sklearn.__version__}",
                flush=True,
            )
        _bundle = bundle
        return bundle


def schedule(rows: list[dict], usual_staff: list[int]) -> dict[int, list[tuple[float, float, int]]]:
    """Staffing -> {station index: [(start, end, staff)]} in minutes after 11:30.

    Each station starts with its usual staff all day; shift plan rows override their own times.
    """
    result: dict[int, list[tuple[float, float, int]]] = {
        index: [(-OPEN_MINUTE, 24 * 60 - OPEN_MINUTE, int(staff))] for index, staff in enumerate(usual_staff)
    }
    for row in rows:
        start = clock_minutes(row["start"]) - OPEN_MINUTE
        end = clock_minutes(row["end"]) - OPEN_MINUTE
        result.setdefault(STATIONS.index(row["station"]), []).append((start, end, int(row["staff"])))
    return result


def clock_minutes(value: str) -> float:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def staff_at(sched: dict, station: int, minute: float) -> int:
    for start, end, staff in reversed(sched.get(station, [])):
        if start <= minute < end:
            return staff
    return 1


def fluid_waits(entries: np.ndarray, sched: dict, mean_service_minutes: np.ndarray) -> np.ndarray:
    """Fluid queueing time (minutes) of every customer, from sorted entry times in minutes after 11:30.

    Each station passes at most `staff / mean service` customers per minute. Under FIFO a
    customer's fluid exit is when the last station's cumulative departures reach their position,
    so later entries never change an earlier customer's value.
    """
    steps = int(FLUID_HORIZON_MINUTES / FLUID_STEP_MINUTES) + 1
    grid = np.arange(steps) * FLUID_STEP_MINUTES
    arrived = np.searchsorted(entries, grid, side="right").astype(float)
    capacity = np.ones((3, steps))
    for station in range(3):
        for start, end, staff in sched.get(station, []):
            capacity[station][(grid >= start) & (grid < end)] = staff
    capacity = capacity / mean_service_minutes[:, None] * FLUID_STEP_MINUTES
    departed = np.zeros((3, steps))
    for step in range(1, steps):
        upstream = arrived[step]
        for station in range(3):
            departed[station, step] = min(upstream, departed[station, step - 1] + capacity[station, step - 1])
            upstream = departed[station, step]
    positions = np.searchsorted(departed[2], np.arange(1, len(entries) + 1) - 1e-9)
    return grid[np.minimum(positions, steps - 1)] - entries


def feature_rows(entries: np.ndarray, sched: dict, mean_service_minutes: np.ndarray) -> list[dict]:
    """Model inputs for each customer in `entries` (sorted, minutes after 11:30), given those before them."""
    fluid = fluid_waits(entries, sched, mean_service_minutes)
    rows = []
    for index, minute in enumerate(entries):
        rows.append(
            {
                "minute_of_service": float(minute),
                "entries_last_15": int(index - np.searchsorted(entries[:index], minute - 15)),
                "entries_last_30": int(index - np.searchsorted(entries[:index], minute - 30)),
                "entries_since_open": index,
                "soup_servers": staff_at(sched, 0, minute),
                "main_servers": staff_at(sched, 1, minute),
                "payment_servers": staff_at(sched, 2, minute),
                "fluid_wait": float(fluid[index]),
            }
        )
    return rows


def predict_rows(rows: list[dict]) -> np.ndarray:
    bundle = load_model()
    matrix = np.array([[row[name] for name in bundle["features"]] for row in rows], dtype=float)
    with warnings.catch_warnings():
        # The model was fitted on a DataFrame; the columns are passed in the same order.
        warnings.filterwarnings("ignore", message="X does not have valid feature names")
        return np.maximum(0.0, bundle["model"].predict(matrix))


def range_notes(row: dict) -> list[str]:
    """Inputs above the simulated range for this half-hour, or staffing never simulated then."""
    bounds = load_model()["training_bounds"]
    half_hour = min(int(row["minute_of_service"] // 30) + 1, 6)
    limits = bounds["by_half_hour"][half_hour]
    labels = {
        "entries_last_15": "Entries in the last 15 minutes",
        "entries_last_30": "Entries in the last 30 minutes",
        "entries_since_open": "Entries since 11:30",
        "fluid_wait": "Fluid estimate",
    }
    notes = []
    for name, label in labels.items():
        if row[name] > limits[f"{name}_max"]:
            notes.append(f"{label} ({row[name]:.0f}) is above anything simulated for this half-hour.")
        elif row[name] > limits[f"{name}_p99"]:
            notes.append(f"{label} ({row[name]:.0f}) is above the 99th percentile simulated for this half-hour.")
    # The trained file calls the staff at a station its servers.
    seen = bounds["servers_by_half_hour"][half_hour]
    for station in STATIONS:
        staff = row[f"{station}_servers"]
        if staff not in seen[station]:
            notes.append(f"{staff} staff at {STATION_LABELS[station]} were never simulated in this half-hour.")
    return notes


def estimate(now_minute: float, entry_minutes: list[float], sched: dict, mean_service_seconds: list[float]) -> dict:
    """Queueing estimate for someone entering at `now_minute`, given today's earlier entries."""
    entries = np.sort(np.maximum(np.array(entry_minutes, dtype=float), OPEN_MINUTE)) - OPEN_MINUTE
    now = now_minute - OPEN_MINUTE
    means = np.array(mean_service_seconds, dtype=float) / 60
    row = feature_rows(np.append(entries[entries <= now], now), sched, means)[-1]
    return {
        "waitMinutes": round(float(predict_rows([row])[0]), 1),
        "fluidWaitMinutes": round(row["fluid_wait"], 1),
        "staff": {station: row[f"{station}_servers"] for station in STATIONS},
        "outOfRange": range_notes(row),
    }


def estimates_for_entries(entry_minutes: list[float], sched: dict, mean_service_seconds: list[float]) -> np.ndarray:
    """Estimate for every entry of one day (sorted, minutes after midnight), each from the entries before it."""
    entries = np.maximum(np.array(entry_minutes, dtype=float), OPEN_MINUTE) - OPEN_MINUTE
    if not len(entries):
        return np.array([])
    return predict_rows(feature_rows(entries, sched, np.array(mean_service_seconds, dtype=float) / 60))


def capacity_per_minute(sched: dict, mean_service_seconds: list[float], minute: float) -> float:
    """People per minute the slowest station can pass at `minute` (minutes after midnight)."""
    return min(
        staff_at(sched, index, minute - OPEN_MINUTE) * 60 / seconds
        for index, seconds in enumerate(mean_service_seconds)
    )
