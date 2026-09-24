import asyncio
import csv
import io
import os
from contextlib import asynccontextmanager
from datetime import datetime
from threading import Lock
from zoneinfo import ZoneInfo

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error

from queue_model import recommend_servers

DATABASE_URL = os.environ["DATABASE_URL"]
LOCAL_TIME = ZoneInfo("Europe/Istanbul")
state_lock = Lock()
model = None
validation_mae = None
sample_count = 0
trained_at = None
model_name = None
cached_plan = None


def model_features(occupancy: int, hour: int, day_of_week: int, menu_category: str):
    category = menu_category.lower()
    return [
        float(occupancy),
        float(hour),
        float(day_of_week),
        float(category == "standard"),
        float(category == "special"),
    ]


def retrain() -> None:
    global model, validation_mae, sample_count, trained_at, model_name
    with psycopg.connect(DATABASE_URL) as connection:
        rows = connection.execute(
            """
            SELECT occupancy,
                   EXTRACT(HOUR FROM recorded_at AT TIME ZONE 'Europe/Istanbul')::int,
                   EXTRACT(DOW FROM recorded_at AT TIME ZONE 'Europe/Istanbul')::int,
                   COALESCE(menu_category, ''),
                   observed_wait_minutes::float8,
                   recorded_at AS event_at
            FROM observations
            WHERE source <> 'demo' AND observed_wait_minutes IS NOT NULL
            UNION ALL
            SELECT queue_at_arrival,
                   EXTRACT(HOUR FROM created_at AT TIME ZONE 'Europe/Istanbul')::int,
                   EXTRACT(DOW FROM created_at AT TIME ZONE 'Europe/Istanbul')::int,
                   COALESCE(menu_category, ''),
                   (EXTRACT(EPOCH FROM (called_at - created_at)) / 60)::float8,
                   created_at AS event_at
            FROM tickets
            WHERE called_at IS NOT NULL
            ORDER BY event_at
            """
        ).fetchall()

    if len(rows) < 10:
        with state_lock:
            model = None
            validation_mae = None
            sample_count = len(rows)
            trained_at = None
            model_name = None
        return

    features = [model_features(row[0], row[1], row[2], row[3]) for row in rows]
    targets = [float(row[4]) for row in rows]
    split = max(8, int(len(rows) * 0.8))
    estimator = (
        HistGradientBoostingRegressor(max_depth=3, max_iter=100, min_samples_leaf=10, random_state=42)
        if len(rows) >= 80
        else LinearRegression()
    )
    estimator.fit(features[:split], targets[:split])
    mae = float(mean_absolute_error(targets[split:], estimator.predict(features[split:])))
    estimator.fit(features, targets)
    with state_lock:
        model = estimator
        validation_mae = round(mae, 2)
        sample_count = len(rows)
        trained_at = datetime.now(LOCAL_TIME).isoformat()
        model_name = type(estimator).__name__


def capacity_plan() -> dict:
    with psycopg.connect(DATABASE_URL) as connection:
        arrivals = connection.execute(
            """
            SELECT EXTRACT(HOUR FROM recorded_at AT TIME ZONE 'Europe/Istanbul')::int,
                   SUM(arrivals)::float8 / GREATEST(1, COUNT(DISTINCT (recorded_at AT TIME ZONE 'Europe/Istanbul')::date))
            FROM observations
            WHERE source <> 'demo' AND recorded_at >= NOW() - INTERVAL '30 days'
            GROUP BY 1 ORDER BY 1
            """
        ).fetchall()
        service = connection.execute(
            """
            SELECT AVG(seconds)::float8 FROM (
              SELECT service_seconds::float8 AS seconds FROM observations
              WHERE source <> 'demo' AND service_seconds IS NOT NULL
              UNION ALL
              SELECT EXTRACT(EPOCH FROM (completed_at - called_at))::float8
              FROM tickets WHERE completed_at IS NOT NULL AND called_at IS NOT NULL
            ) samples WHERE seconds > 0 AND seconds <= 3600
            """
        ).fetchone()[0]

    if not arrivals:
        return {"status": "needs-arrival-data", "serviceSecondsMean": service, "hours": [], "shifts": []}
    if service is None:
        return {"status": "needs-service-data", "serviceSecondsMean": None, "hours": [], "shifts": []}
    service_per_hour = 3600 / service
    hours = [
        recommend_servers(float(rate), service_per_hour, int(hour))
        for hour, rate in arrivals
        if 8 <= int(hour) <= 20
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
        "serviceSecondsMean": round(service, 2),
        "targetWaitMinutes": 10,
        "hours": hours,
        "shifts": shifts,
    }


async def periodic_retraining() -> None:
    global cached_plan
    while True:
        try:
            await asyncio.to_thread(retrain)
            await asyncio.to_thread(refresh_plan_cache)
        except Exception as error:
            print(f"Model retraining failed: {error}", flush=True)
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(periodic_retraining())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="QueueBrew prediction service", lifespan=lifespan)


@app.get("/health")
def health():
    with state_lock:
        return {"ready": model is not None, "samples": sample_count}


@app.get("/predict")
def predict(
    occupancy: int = Query(ge=0, le=1000),
    hour: int = Query(ge=0, le=23),
    dayOfWeek: int | None = Query(default=None, ge=0, le=6),
    menuCategory: str = Query(default="", max_length=80),
):
    with state_lock:
        current_model = model
        mae = validation_mae
        samples = sample_count
        last_trained = trained_at
        algorithm = model_name
    if current_model is None:
        plan = get_plan()
        row = next((item for item in plan["hours"] if item["hour"] == hour), None)
        if row is None or row["analyticalWaitMinutes"] is None:
            raise HTTPException(status_code=503, detail="Arrival and service readings are required")
        return {
            "waitMinutes": row["analyticalWaitMinutes"],
            "recommendedStaff": row["recommendedStaff"],
            "validationMae": None,
            "trainingSamples": samples,
            "trainedAt": None,
            "algorithm": "M/M/c",
        }
    day = dayOfWeek if dayOfWeek is not None else (datetime.now(LOCAL_TIME).weekday() + 1) % 7
    wait = max(0, min(180, float(current_model.predict(
        [model_features(occupancy, hour, day, menuCategory)]
    )[0])))
    plan = get_plan()
    staffing = next(
        (item["recommendedStaff"] for item in plan["hours"] if item["hour"] == hour),
        None,
    )
    return {
        "waitMinutes": round(wait, 1),
        "recommendedStaff": staffing,
        "validationMae": mae,
        "trainingSamples": samples,
        "trainedAt": last_trained,
        "algorithm": algorithm,
    }


@app.get("/plan")
def plan():
    return refresh_plan_cache()


@app.get("/arena.csv")
def arena_export():
    plan = refresh_plan_cache()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "hour", "arrival_rate_per_hour", "mean_service_seconds",
        "recommended_servers", "mmc_wait_minutes", "simulation_wait_minutes",
    ])
    for row in plan["hours"]:
        writer.writerow([
            row["hour"], row["arrivalRate"], plan["serviceSecondsMean"],
            row["recommendedStaff"], row["analyticalWaitMinutes"],
            row["simulatedWaitMinutes"],
        ])
    return Response(content=output.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=queuebrew-arena-input.csv"})


def get_plan() -> dict:
    with state_lock:
        current = cached_plan
    return current if current is not None else refresh_plan_cache()


def refresh_plan_cache() -> dict:
    global cached_plan
    current = capacity_plan()
    with state_lock:
        cached_plan = current
    return current
