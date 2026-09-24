import asyncio
import math
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from threading import Lock

import psycopg
from fastapi import FastAPI, HTTPException, Query
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error

DATABASE_URL = os.environ["DATABASE_URL"]
state_lock = Lock()
model = None
validation_mae = None
sample_count = 0
trained_at = None


def retrain() -> None:
    global model, validation_mae, sample_count, trained_at

    with psycopg.connect(DATABASE_URL) as connection:
        rows = connection.execute(
            """
            SELECT occupancy,
                   EXTRACT(HOUR FROM recorded_at AT TIME ZONE 'Europe/Istanbul'),
                   observed_wait_minutes
            FROM observations
            WHERE observed_wait_minutes IS NOT NULL
            ORDER BY recorded_at
            """
        ).fetchall()

    if len(rows) < 10:
        return

    features = [[float(row[0]), float(row[1])] for row in rows]
    targets = [float(row[2]) for row in rows]
    split = max(8, int(len(rows) * 0.8))

    evaluation_model = LinearRegression().fit(features[:split], targets[:split])
    mae = float(
        mean_absolute_error(targets[split:], evaluation_model.predict(features[split:]))
    )
    serving_model = LinearRegression().fit(features, targets)

    with state_lock:
        model = serving_model
        validation_mae = round(mae, 1)
        sample_count = len(rows)
        trained_at = datetime.now(timezone.utc).isoformat()


async def periodic_retraining() -> None:
    while True:
        try:
            await asyncio.to_thread(retrain)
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
):
    with state_lock:
        current_model = model
        mae = validation_mae
        samples = sample_count
        last_trained = trained_at

    if current_model is None:
        raise HTTPException(status_code=503, detail="Model is training")

    wait = max(1, min(90, float(current_model.predict([[occupancy, hour]])[0])))
    return {
        "waitMinutes": round(wait, 1),
        "recommendedStaff": max(2, math.ceil(occupancy / 12) + 1),
        "validationMae": mae,
        "trainingSamples": samples,
        "trainedAt": last_trained,
    }
