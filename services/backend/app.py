import asyncio
import logging
from contextlib import asynccontextmanager

import datamode
import model
import simulation
from auth import ensure_bootstrap_admins, limit_admin_write, require_admin, require_staff
from auth import router as auth_router
from cafeteria import Profile, get_profile, save_profile
from config import FRONTEND_ORIGIN, RETRAIN_INTERVAL_SECONDS, validate_runtime_config
from database import initialize_database
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from notifications import router as push_router
from observations import limit_heavy_read
from observations import router as observations_router
from payments import router as payments_router
from tickets import router as tickets_router


class IdleCircuitLogFilter(logging.Filter):
    """Hide the virtual circuit's idle polls while simulation mode is off."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            path, status = args[2], args[4]
            return not (status == 409 and str(path).startswith("/api/simulation/clock"))
        return True


logging.getLogger("uvicorn.access").addFilter(IdleCircuitLogFilter())


async def periodic_retraining() -> None:
    while True:
        await asyncio.sleep(RETRAIN_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(model.retrain)
            await asyncio.to_thread(model.refresh_plan_cache)
        except Exception as error:
            print(f"Model retraining failed: {error}", flush=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_runtime_config()
    initialize_database()
    ensure_bootstrap_admins()
    await asyncio.to_thread(model.retrain)
    await asyncio.to_thread(model.refresh_plan_cache)
    tasks = [asyncio.create_task(periodic_retraining()), asyncio.create_task(simulation.run_clock())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        if simulation.enabled():
            simulation.persist_now()


app = FastAPI(title="QueueBrew API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN] + (["http://127.0.0.1:3000"] if FRONTEND_ORIGIN == "http://localhost:3000" else []),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.include_router(auth_router)
app.include_router(simulation.router)
app.include_router(observations_router)
app.include_router(tickets_router)
app.include_router(payments_router)
app.include_router(push_router)


@app.exception_handler(HTTPException)
async def http_error(request: Request, error: HTTPException):
    if request.url.path.startswith("/api/"):
        return PlainTextResponse(f"{error.detail}\n", status_code=error.status_code, headers=error.headers)
    return JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    if request.url.path.startswith("/api/"):
        path = request.url.path
        if path.startswith("/api/admin/"):
            messages = [
                f"{'.'.join(str(part) for part in item['loc'][1:])}: {item['msg']}".lstrip(": ")
                for item in error.errors()
            ]
            return PlainTextResponse("Invalid settings\n" + "\n".join(messages) + "\n", status_code=400)
        detail = (
            "Invalid observation"
            if path == "/api/observations"
            else "Invalid push subscription"
            if path.endswith("/subscription")
            else "Invalid ticket"
            if path.startswith("/api/tickets")
            else "Invalid payment"
            if path.startswith(("/api/payments", "/api/simulation/payments"))
            else "Invalid request"
        )
        return PlainTextResponse(f"{detail}\n", status_code=400)
    return JSONResponse({"detail": error.errors()}, status_code=422)


@app.get("/api/health")
def api_health():
    return {"status": "ok"}


@app.get("/health")
def model_health():
    return model.model_health()


@app.get("/api/config")
def cafeteria_config():
    return {"profile": get_profile().model_dump(), "mode": datamode.current_mode()}


@app.post("/api/admin/config", dependencies=[Depends(limit_admin_write)])
async def update_cafeteria_config(profile: Profile, admin: dict = Depends(require_admin)):
    saved = save_profile(profile, admin["email"])
    await asyncio.to_thread(model.retrain)
    await asyncio.to_thread(model.refresh_plan_cache)
    return {"profile": saved.model_dump(), "mode": datamode.current_mode()}


@app.get("/api/predict", dependencies=[Depends(require_staff), Depends(limit_heavy_read)])
@app.get("/predict", dependencies=[Depends(require_staff), Depends(limit_heavy_read)])
def predict(
    occupancy: int = Query(ge=0, le=1000),
    hour: int = Query(ge=0, le=23),
    dayOfWeek: int | None = Query(default=None, ge=0, le=6),
    menuCategory: str = Query(default="", max_length=80),
):
    result = model.prediction(occupancy, hour, dayOfWeek, menuCategory)
    if result is None:
        raise HTTPException(status_code=503, detail="Arrival and service readings are required")
    return result


@app.get("/api/plan", dependencies=[Depends(require_staff), Depends(limit_heavy_read)])
@app.get("/plan", dependencies=[Depends(require_staff), Depends(limit_heavy_read)])
def plan():
    return model.refresh_plan_cache()


@app.get("/api/arena.csv", dependencies=[Depends(require_staff), Depends(limit_heavy_read)])
@app.get("/arena.csv", dependencies=[Depends(require_staff), Depends(limit_heavy_read)])
def arena_export():
    return Response(
        content=model.arena_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=queuebrew-arena-input.csv"},
    )
