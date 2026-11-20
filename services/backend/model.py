import csv
import io
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from threading import Lock

import clock
import datamode
from cafeteria import get_profile
from config import BOOSTING_MIN_SAMPLES, HISTORY_DAYS, MIN_SERVICE_SAMPLES, MIN_TRAINING_SAMPLES
from database import connection
from queue_model import recommend_servers
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error

state_lock = Lock()
model = None
validation_mae = None
sample_count = 0
trained_at = None
model_name = None
cached_plan = None


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


model_categories: tuple[str, ...] = ()


def model_features(occupancy: int, hour: int, day_of_week: int, menu_category: str, categories: tuple[str, ...]):
    category = menu_category.lower()
    return [float(occupancy), float(hour), float(day_of_week)] + [float(category == item) for item in categories]


def retrain() -> None:
    global model, validation_mae, sample_count, trained_at, model_name, model_categories
    profile = get_profile()
    local_time = profile.zone
    categories = tuple(profile.menuCategories)
    with connection() as db:
        observations = db.execute(
            """SELECT occupancy, recorded_at, COALESCE(menu_category, '') AS menu_category,
                      observed_wait_minutes
               FROM observations
               WHERE source = ? AND observed_wait_minutes IS NOT NULL""",
            (datamode.observation_source(),),
        ).fetchall()
        tickets = db.execute(
            """SELECT queue_at_arrival, created_at, called_at,
                      COALESCE(menu_category, '') AS menu_category
               FROM tickets WHERE called_at IS NOT NULL AND mode = ?""",
            (datamode.current_mode(),),
        ).fetchall()

    samples = []
    for row in observations:
        event = parse_time(row["recorded_at"])
        samples.append((event, int(row["occupancy"]), row["menu_category"], float(row["observed_wait_minutes"])))
    for row in tickets:
        event = parse_time(row["created_at"])
        wait = (parse_time(row["called_at"]) - event).total_seconds() / 60
        samples.append((event, int(row["queue_at_arrival"]), row["menu_category"], wait))
    samples.sort(key=lambda sample: sample[0])

    if len(samples) < MIN_TRAINING_SAMPLES:
        with state_lock:
            model = None
            validation_mae = None
            sample_count = len(samples)
            trained_at = None
            model_name = None
        return

    features = []
    targets = []
    for event, occupancy, category, wait in samples:
        local = event.astimezone(local_time)
        features.append(model_features(occupancy, local.hour, (local.weekday() + 1) % 7, category, categories))
        targets.append(wait)
    split = min(len(samples) - 1, max(MIN_TRAINING_SAMPLES - 2, int(len(samples) * 0.8)))
    estimator = (
        HistGradientBoostingRegressor(max_depth=3, max_iter=100, min_samples_leaf=10, random_state=42)
        if len(samples) >= BOOSTING_MIN_SAMPLES
        else LinearRegression()
    )
    estimator.fit(features[:split], targets[:split])
    mae = float(mean_absolute_error(targets[split:], estimator.predict(features[split:])))
    estimator.fit(features, targets)
    with state_lock:
        model = estimator
        validation_mae = round(mae, 2)
        sample_count = len(samples)
        trained_at = clock.now().astimezone(local_time).isoformat()
        model_name = type(estimator).__name__
        model_categories = categories


def profile_service_seconds(profile) -> float:
    """Mean service time of the bottleneck station, mixing wet and dry dishes by the profile's share."""
    return max(
        station.serviceSeconds
        if station.wetServiceSeconds is None
        else station.serviceSeconds * (1 - profile.wetShare) + station.wetServiceSeconds * profile.wetShare
        for station in profile.stations
    )


def bottleneck_seconds_per_customer(profile) -> float:
    """Seconds per customer at the slowest station given its configured server count."""
    return max(
        (
            station.serviceSeconds
            if station.wetServiceSeconds is None
            else station.serviceSeconds * (1 - profile.wetShare) + station.wetServiceSeconds * profile.wetShare
        )
        / station.servers
        for station in profile.stations
    )


def capacity_plan() -> dict:
    profile = get_profile()
    local_time = profile.zone
    cutoff = clock.iso(clock.now() - timedelta(days=HISTORY_DAYS))
    with connection() as db:
        arrivals = db.execute(
            """SELECT recorded_at, arrivals FROM observations
               WHERE source = ? AND recorded_at >= ?""",
            (datamode.observation_source(), cutoff),
        ).fetchall()
        service_observations = db.execute(
            """SELECT service_seconds FROM observations
               WHERE source = ? AND service_seconds IS NOT NULL""",
            (datamode.observation_source(),),
        ).fetchall()
        completed_tickets = db.execute(
            """SELECT called_at, completed_at FROM tickets
               WHERE completed_at IS NOT NULL AND called_at IS NOT NULL AND mode = ?""",
            (datamode.current_mode(),),
        ).fetchall()

    totals = defaultdict(float)
    days = defaultdict(set)
    for row in arrivals:
        event = parse_time(row["recorded_at"]).astimezone(local_time)
        totals[event.hour] += int(row["arrivals"])
        days[event.hour].add(event.date())
    seconds = [float(row["service_seconds"]) for row in service_observations]
    seconds.extend(
        (parse_time(row["completed_at"]) - parse_time(row["called_at"])).total_seconds() for row in completed_tickets
    )
    seconds = [value for value in seconds if 0 < value <= 3600]
    service_mean = sum(seconds) / len(seconds) if len(seconds) >= MIN_SERVICE_SAMPLES else None
    service_source = "measured"
    if service_mean is None:
        # Until enough service times are measured, plan with the slowest station's configured mean.
        service_mean = profile_service_seconds(profile)
        service_source = "profile"

    if not arrivals:
        return {
            "status": "needs-arrival-data",
            "serviceSecondsMean": round(service_mean, 2),
            "serviceSource": service_source,
            "hours": [],
            "shifts": [],
        }
    service_per_hour = 3600 / service_mean
    hours = [
        recommend_servers(
            totals[hour] / max(1, len(days[hour])),
            service_per_hour,
            hour,
            profile.targetWaitMinutes,
            profile.maxUtilization,
            profile.maxServers,
        )
        for hour in sorted(totals)
        if profile.openHour <= hour < profile.closeHour
    ]
    shifts = []
    for row in hours:
        staff = row["recommendedStaff"]
        if staff is None:
            continue
        if shifts and shifts[-1]["staff"] == staff and shifts[-1]["endHour"] == row["hour"]:
            shifts[-1]["endHour"] = row["hour"] + 1
        else:
            shifts.append({"startHour": row["hour"], "endHour": row["hour"] + 1, "staff": staff})
    return {
        "status": "ready",
        "serviceSecondsMean": round(service_mean, 2),
        "serviceSource": service_source,
        "targetWaitMinutes": profile.targetWaitMinutes,
        "maxServers": profile.maxServers,
        "hours": hours,
        "shifts": shifts,
    }


def refresh_plan_cache() -> dict:
    global cached_plan
    current = capacity_plan()
    with state_lock:
        cached_plan = current
    return current


def get_plan() -> dict:
    with state_lock:
        current = cached_plan
    return current if current is not None else refresh_plan_cache()


def prediction(occupancy: int, hour: int, day_of_week: int | None = None, menu_category: str = "") -> dict | None:
    with state_lock:
        estimator = model
        mae = validation_mae
        samples = sample_count
        last_trained = trained_at
        algorithm = model_name
        categories = model_categories
    plan = get_plan()
    staffing = next((row for row in plan["hours"] if row["hour"] == hour), None)
    if estimator is None:
        analytical = staffing["analyticalWaitMinutes"] if staffing else None
        if analytical is None and occupancy <= 0:
            return None
        # Steady-state M/M/c ignores a backlog that has already formed, so also clear the people
        # in line at the bottleneck station's current service rate and report the larger wait.
        backlog = occupancy * bottleneck_seconds_per_customer(get_profile()) / 60
        wait = max(analytical or 0.0, backlog)
        return {
            "waitMinutes": round(min(wait, 180), 1),
            "recommendedStaff": staffing["recommendedStaff"] if staffing else None,
            "validationMae": None,
            "trainingSamples": samples,
            "trainedAt": None,
            "algorithm": "Queue backlog" if backlog >= (analytical or 0.0) else "M/M/c",
        }
    local_now = clock.now().astimezone(get_profile().zone)
    day = day_of_week if day_of_week is not None else (local_now.weekday() + 1) % 7
    features = model_features(occupancy, hour, day, menu_category, categories)
    wait = max(0, min(180, float(estimator.predict([features])[0])))
    return {
        "waitMinutes": round(wait, 1),
        "recommendedStaff": staffing["recommendedStaff"] if staffing else None,
        "validationMae": mae,
        "trainingSamples": samples,
        "trainedAt": last_trained,
        "algorithm": algorithm,
    }


def model_health() -> dict:
    with state_lock:
        return {"ready": model is not None, "samples": sample_count}


def arena_csv() -> str:
    plan = refresh_plan_cache()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "hour",
            "arrival_rate_per_hour",
            "mean_service_seconds",
            "recommended_servers",
            "mmc_wait_minutes",
            "simulation_wait_minutes",
        ]
    )
    for row in plan["hours"]:
        writer.writerow(
            [
                row["hour"],
                row["arrivalRate"],
                plan["serviceSecondsMean"],
                row["recommendedStaff"],
                row["analyticalWaitMinutes"],
                row["simulatedWaitMinutes"],
            ]
        )
    return output.getvalue()
