import asyncio
import logging
from contextlib import asynccontextmanager

import analytical
import arena_evaluation
import arrival_kpis
import clock
import counter_coverage
import datamode
import historical_replay
import kpis
import model
import notifications
import occupancy
import shift_comparison
import simulation
import staffing
import station_work
import stopwatch
import wait_model
from auth import ensure_bootstrap_admins, limit_admin_write, require_admin
from auth import router as auth_router
from cafeteria import Profile, get_profile, save_profile
from config import FRONTEND_ORIGIN, validate_runtime_config
from database import initialize_database
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from observations import limit_heavy_read
from observations import router as observations_router
from payments import router as payments_router
from shifts import router as shifts_router
from surveys import router as surveys_router


class IdleCircuitLogFilter(logging.Filter):
    """Hide the virtual circuit's idle polls while simulation mode is off."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            path, status = args[2], args[4]
            return not (status == 409 and str(path).startswith("/api/simulation/clock"))
        return True


logging.getLogger("uvicorn.access").addFilter(IdleCircuitLogFilter())


def warm_up_wait_model() -> None:
    """Load the model file and run one estimate, so the first dashboard request is not slow."""
    try:
        model.current_estimate()
        profile = get_profile()
        sched = wait_model.schedule([], profile.usual_staff(), profile.service_seconds())
        wait_model.estimate(wait_model.OPEN_MINUTE, [], sched, profile.service_seconds())
    except wait_model.ModelLoadError as error:
        print(f"Wait estimates are unavailable: {error}", flush=True)


async def warm_register_check() -> None:
    """Compute the register check of closed days once, so the Model page opens quickly."""
    try:
        await asyncio.to_thread(model.field_check)
    except Exception as error:
        print(f"Register check warm-up failed: {error}", flush=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_runtime_config()
    push_enabled = notifications.configured()
    initialize_database()
    ensure_bootstrap_admins()
    await asyncio.to_thread(warm_up_wait_model)
    tasks = [asyncio.create_task(simulation.run_clock()), asyncio.create_task(warm_register_check())]
    if push_enabled:
        tasks.append(asyncio.create_task(notifications.run_alerts()))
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
    allow_origins=[FRONTEND_ORIGIN] + (["http://127.0.0.1:3001"] if FRONTEND_ORIGIN == "http://localhost:3001" else []),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.include_router(auth_router)
app.include_router(arena_evaluation.router)
app.include_router(simulation.router)
app.include_router(observations_router)
app.include_router(payments_router)
app.include_router(shifts_router)
app.include_router(analytical.router)
app.include_router(surveys_router)
app.include_router(stopwatch.router)
app.include_router(kpis.router)
app.include_router(shift_comparison.router)
app.include_router(station_work.router)
app.include_router(counter_coverage.router)
app.include_router(arrival_kpis.router)
app.include_router(historical_replay.router)
app.include_router(notifications.router)
app.include_router(occupancy.router)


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
            if path in ("/api/observations", "/api/simulation/observations")
            else "Invalid payment"
            if path.startswith(("/api/payments", "/api/simulation/payments"))
            else "Invalid request"
        )
        return PlainTextResponse(f"{detail}\n", status_code=400)
    return JSONResponse({"detail": error.errors()}, status_code=422)


@app.get("/api/health")
def api_health():
    return {"status": "ok"}


@app.get("/api/config")
def cafeteria_config():
    """The profile in effect (measured values where automatic), the profile as saved, and the measurements."""
    stored = get_profile()
    mode = datamode.current_mode()
    effective, measured = staffing.effective_profile(mode, stored)
    return {"profile": effective.model_dump(), "stored": stored.model_dump(), "measured": measured, "mode": mode}


@app.post("/api/admin/config", dependencies=[Depends(limit_admin_write)])
def update_cafeteria_config(profile: Profile, admin: dict = Depends(require_admin)):
    saved = save_profile(profile, admin["email"])
    # Automatic plans from today on follow the new profile.
    staffing.forget_automatic_plans(clock.real_now().astimezone(saved.zone).date())
    return cafeteria_config()


@app.get("/api/admin/model", dependencies=[Depends(limit_heavy_read)])
def model_check(_: dict = Depends(require_admin)):
    return model.field_check()
