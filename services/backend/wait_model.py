"""Queueing-time estimate from door entries and the shift plan (Industrial Engineering model, version 2b).

The model answers "if I enter now, how many minutes will I queue?" for the serving line
soup and side dish, main dish, payment. Service time is not included. Its inputs are the door
entries of the day (entry direction only), the shift plan, and the clock.

A deterministic fluid model passes the entries through the three stations at
`staff / mean service time`; gradient boosting trained on the IE simulation corrects that
estimate. `wait_model.joblib` and the feature definitions come unchanged from the hand-off
(`docs/wait-model.md`). Its accuracy figures describe agreement with the simulation, not the
field.

Times are counted from the opening time in the cafeteria profile, so the service can move to other
hours. The training days were 3.5 hours long: a longer service day uses the fluid estimate alone,
all day, so the estimate never jumps between the two methods.
"""

import warnings
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

import numpy as np
from cafeteria import Profile, minutes_of

MODEL_PATH = Path(__file__).with_name("wait_model.joblib")
# Length of the simulated service days (11:30 to 15:00) the model was trained on.
TRAINED_MINUTES = 210
STATIONS = ("soup", "main", "payment")
# Held-out simulated days, gradient boosting, one row per customer (IE outputs/metrics_overall.csv).
SIMULATION_MAE_MINUTES = 0.503
FLUID_STEP_MINUTES = 0.1
# How long after closing the fluid queue keeps running, so the last entrants still get out.
FLUID_OVERRUN_MINUTES = 90.0

_lock = Lock()
_bundle: dict | None = None


class ModelLoadError(Exception):
    """The model file is missing, unreadable, or incomplete."""


@dataclass(frozen=True)
class Window:
    """Service hours in minutes after local midnight. Estimates outside them are refused."""

    open: int
    close: int

    @property
    def learned(self) -> bool:
        """Whether the trained correction covers the whole service day."""
        return self.close - self.open <= TRAINED_MINUTES

    @property
    def horizon(self) -> float:
        # Never shorter than on a training day, so a long line still drains.
        return max(self.close - self.open, TRAINED_MINUTES) + FLUID_OVERRUN_MINUTES

    def contains(self, minute: float) -> bool:
        return self.open <= minute < self.close


def service_window(profile: Profile) -> Window:
    return Window(minutes_of(profile.openTime), minutes_of(profile.closeTime))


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


def split_serving(staff: int, soup_seconds: float, main_seconds: float) -> tuple[float, float]:
    """How the serving counter's staff share soup and side dish and the main dish, as the model needs them.

    Each extra person goes where the counter is slowest, as the IE plans do (2: one each,
    3: a second at the main dish, 4: two each). One person alone does both steps for each
    customer in turn, which is the same throughput as sharing their time in proportion.
    """
    if staff <= 1:
        total = soup_seconds + main_seconds
        return soup_seconds / total, main_seconds / total
    soup, main = 1, 1
    for _ in range(staff - 2):
        if soup / soup_seconds <= main / main_seconds:
            soup += 1
        else:
            main += 1
    return soup, main


def schedule(rows: list[dict], usual_staff: dict[str, int], mean_service_seconds: list[float], window: Window) -> dict:
    """Staffing -> {model station index: [(start, end, staff)]} in minutes after opening.

    `usual_staff` and the shift plan `rows` count people at the serving counter and the register;
    the counter's staff are split between soup and side dish and the main dish. Each station starts
    with its usual staff all day, and plan rows override their own times.
    """
    soup_seconds, main_seconds = mean_service_seconds[0], mean_service_seconds[1]
    result: dict[int, list[tuple[float, float, float]]] = {0: [], 1: [], 2: []}

    def add(station: str, start: float, end: float, staff: int) -> None:
        if station == "serving":
            soup, main = split_serving(staff, soup_seconds, main_seconds)
            result[0].append((start, end, soup))
            result[1].append((start, end, main))
        else:
            result[2].append((start, end, staff))

    for station, staff in usual_staff.items():
        add(station, -window.open, 24 * 60 - window.open, int(staff))
    for row in rows:
        add(
            row["station"],
            minutes_of(row["start"]) - window.open,
            minutes_of(row["end"]) - window.open,
            int(row["staff"]),
        )
    return result


def staff_at(sched: dict, station: int, minute: float) -> float:
    for start, end, staff in reversed(sched.get(station, [])):
        if start <= minute < end:
            return staff
    return 1


def fluid_waits(entries: np.ndarray, sched: dict, mean_service_minutes: np.ndarray, horizon: float) -> np.ndarray:
    """Fluid queueing time (minutes) of every customer, from sorted entry times in minutes after opening.

    Each station passes at most `staff / mean service` customers per minute. Under FIFO a
    customer's fluid exit is when the last station's cumulative departures reach their position,
    so later entries never change an earlier customer's value.
    """
    steps = int(horizon / FLUID_STEP_MINUTES) + 1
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


def feature_rows(entries: np.ndarray, sched: dict, mean_service_minutes: np.ndarray, horizon: float) -> list[dict]:
    """Model inputs for each customer in `entries` (sorted, minutes after opening), given those before them."""
    fluid = fluid_waits(entries, sched, mean_service_minutes, horizon)
    rows = []
    for index, minute in enumerate(entries):
        rows.append(
            {
                "minute_of_service": float(minute),
                "entries_last_15": int(index - np.searchsorted(entries[:index], minute - 15)),
                "entries_last_30": int(index - np.searchsorted(entries[:index], minute - 30)),
                "entries_since_open": index,
                # One person sharing two steps counts as one at each for the learned correction.
                "soup_servers": max(1, int(staff_at(sched, 0, minute))),
                "main_servers": max(1, int(staff_at(sched, 1, minute))),
                "payment_servers": max(1, int(staff_at(sched, 2, minute))),
                "fluid_wait": float(fluid[index]),
            }
        )
    return rows


def predict_rows(rows: list[dict], window: Window) -> np.ndarray:
    if not window.learned:
        return np.array([row["fluid_wait"] for row in rows], dtype=float)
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
        "entries_since_open": "Entries since opening",
        "fluid_wait": "Fluid estimate",
    }
    notes = []
    for name, label in labels.items():
        if row[name] > limits[f"{name}_max"]:
            notes.append(f"{label} ({row[name]:.0f}) is above anything simulated for this half-hour.")
        elif row[name] > limits[f"{name}_p99"]:
            notes.append(f"{label} ({row[name]:.0f}) is above the 99th percentile simulated for this half-hour.")
    # The trained file calls the staff of each step its servers.
    seen = bounds["servers_by_half_hour"][half_hour]
    if any(row[f"{station}_servers"] not in seen[station] for station in STATIONS):
        notes.append("This staffing was never simulated in this half-hour.")
    return notes


def estimate(
    now_minute: float, entry_minutes: list[float], sched: dict, mean_service_seconds: list[float], window: Window
) -> dict:
    """Queueing estimate for someone entering at `now_minute`, given today's earlier entries."""
    entries = np.sort(np.maximum(np.array(entry_minutes, dtype=float), window.open)) - window.open
    now = now_minute - window.open
    means = np.array(mean_service_seconds, dtype=float) / 60
    row = feature_rows(np.append(entries[entries <= now], now), sched, means, window.horizon)[-1]
    return {
        "waitMinutes": round(float(predict_rows([row], window)[0]), 1),
        "fluidWaitMinutes": round(row["fluid_wait"], 1),
        # "learned" is the trained model; "fluid" the simpler queue calculation for longer days.
        "basis": "learned" if window.learned else "fluid",
        "outOfRange": range_notes(row) if window.learned else [],
    }


def estimates_for_entries(
    entry_minutes: list[float], sched: dict, mean_service_seconds: list[float], window: Window
) -> np.ndarray:
    """Estimate for every entry of one day (sorted, minutes after midnight), each from the entries before it."""
    entries = np.maximum(np.array(entry_minutes, dtype=float), window.open) - window.open
    if not len(entries):
        return np.array([])
    means = np.array(mean_service_seconds, dtype=float) / 60
    return predict_rows(feature_rows(entries, sched, means, window.horizon), window)
