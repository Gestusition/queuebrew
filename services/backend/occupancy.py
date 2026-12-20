"""Historical people-inside counts with an explicit source and baseline."""

from datetime import datetime, time, timedelta
from sqlite3 import Connection

import clock
import datamode
import simulation
from auth import limit_admin_write, require_admin, require_sensor
from cafeteria import Profile, get_profile
from counter_coverage import MAX_HEARTBEAT_GAP
from database import connection
from fastapi import APIRouter, Depends, HTTPException
from observations import limit_heavy_read
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

router = APIRouter()
DAYS = 7


class EmptyRoomConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    empty: bool = Field(strict=True)


@router.post("/api/admin/occupancy/baseline", dependencies=[Depends(limit_admin_write)])
def confirm_empty(payload: EmptyRoomConfirmation, admin: dict = Depends(require_admin)):
    if not payload.empty:
        raise HTTPException(400, "Confirm the cafeteria and doorway are empty.")
    if datamode.is_simulation():
        raise HTTPException(409, "Switch to Live to confirm that the real cafeteria is empty.")
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        now = clock.real_now()
        span = db.execute("SELECT id, through_at FROM counter_coverage ORDER BY id DESC LIMIT 1").fetchone()
        if not span or span["through_at"] < clock.iso(now - MAX_HEARTBEAT_GAP):
            raise HTTPException(409, "Wait for a healthy door counter before confirming an empty cafeteria.")
        db.execute(
            "INSERT INTO occupancy_baselines (confirmed_at, coverage_id, confirmed_by) VALUES (?, ?, ?)",
            (clock.iso(now), span["id"], admin["email"]),
        )
    return {"confirmedAt": clock.iso(now)}


def service_buckets(profile: Profile, now: datetime):
    last_day = now.astimezone(profile.zone).date()
    opening = time.fromisoformat(profile.openTime)
    closing = time.fromisoformat(profile.closeTime)
    for offset in range(DAYS - 1, -1, -1):
        day = last_day - timedelta(days=offset)
        start = datetime.combine(day, opening, profile.zone)
        close = datetime.combine(day, closing, profile.zone)
        while start < close:
            end = min(close, start.replace(minute=0) + timedelta(hours=1))
            start_at, end_at = clock.iso(start), clock.iso(end)
            if start_at < end_at:
                yield day.isoformat(), start.hour, start_at, end_at
            start = end


def live_peaks(db: Connection, buckets: list, through: str) -> dict:
    spans = db.execute(
        """SELECT b.confirmed_at AS start, c.stream_id, MIN(c.through_at, ?) AS end
           FROM occupancy_baselines b JOIN counter_coverage c ON c.id = b.coverage_id
           WHERE c.through_at >= ? AND b.confirmed_at < MIN(c.through_at, ?)
           ORDER BY b.confirmed_at""",
        (through, buckets[0][2], through),
    ).fetchall()
    peaks = {}
    for index, span in enumerate(spans):
        end = min(span["end"], spans[index + 1]["start"]) if index + 1 < len(spans) else span["end"]
        windows = [(start, stop) for _, _, start, stop in buckets if span["start"] <= start < stop <= end]
        if not windows:
            continue
        events = iter(
            db.execute(
                """SELECT COALESCE(captured_at, recorded_at) AS crossing_at, captured_at,
                          arrivals, departures, counter_stream_id FROM observations
                   WHERE source = 'sensor' AND recorded_at > ? AND recorded_at <= ?
                   AND COALESCE(captured_at, recorded_at) < ?
                   ORDER BY crossing_at, id""",
                (span["start"], end, windows[-1][1]),
            )
        )
        event = next(events, None)
        count = 0
        reliable = True
        for start, stop in windows:
            peak = None
            while event is not None and event["crossing_at"] < stop:
                if (
                    event["counter_stream_id"] != span["stream_id"]
                    or not event["captured_at"]
                    or event["captured_at"] <= span["start"]
                ):
                    reliable = False
                    break
                at = event["crossing_at"]
                if at > start:
                    peak = count if peak is None else max(peak, count)
                count += event["arrivals"] - event["departures"]
                if count < 0:
                    reliable = False
                    break
                if at >= start:
                    peak = count if peak is None else max(peak, count)
                event = next(events, None)
            if not reliable:
                break
            peaks[start] = count if peak is None else peak
    return peaks


def simulation_peaks(db: Connection, buckets: list, now: datetime, epoch: int, profile: Profile) -> dict:
    through = clock.iso(now)
    points = db.execute(
        """SELECT start_at, through_at, simulation_epoch, peak_people FROM simulation_occupancy_hours
           WHERE start_at >= ? AND through_at <= ?""",
        (buckets[0][2], through),
    ).fetchall()
    point_days = [(datetime.fromisoformat(row["start_at"]).astimezone(profile.zone).date(), row) for row in points]
    latest = {}
    for day, point in point_days:
        latest[day] = max(latest.get(day, -1), point["simulation_epoch"])
    today = now.astimezone(profile.zone).date()
    for day in latest.keys() - {today}:
        # A newer run can have crossings before it completes an occupancy hour.
        start = datetime.combine(day, time.min, profile.zone)
        seen = db.execute(
            """SELECT MAX(simulation_epoch) FROM observations WHERE source = 'simulation'
               AND recorded_at >= ? AND recorded_at < ?""",
            (clock.iso(start), clock.iso(start + timedelta(days=1))),
        ).fetchone()[0]
        if seen is not None:
            latest[day] = max(latest[day], seen)
    latest[today] = epoch
    candidates = {(start, end) for _, _, start, end in buckets}
    return {
        row["start_at"]: row["peak_people"]
        for day, row in point_days
        if row["simulation_epoch"] == latest[day] and (row["start_at"], row["through_at"]) in candidates
    }


@router.get("/api/admin/occupancy", dependencies=[Depends(require_admin), Depends(limit_heavy_read)])
def history():
    mode = datamode.current_mode()
    now, epoch = simulation.clock_and_epoch() if mode == "simulation" else (clock.real_now(), None)
    profile = get_profile()
    buckets = list(service_buckets(profile, now))
    with connection() as db:
        db.execute("BEGIN")
        if not buckets:
            peaks = {}
        elif epoch is None:
            peaks = live_peaks(db, buckets, clock.iso(now))
        else:
            peaks = simulation_peaks(db, buckets, now, epoch, profile)
    return {
        "mode": mode,
        "cells": [{"day": day, "hour": hour, "peakPeople": peaks.get(start)} for day, hour, start, _ in buckets],
    }


class SimulationHour(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: AwareDatetime
    through: AwareDatetime
    peakPeople: int = Field(ge=0, le=100_000, strict=True)


class SimulationOccupancy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    simulationEpoch: int = Field(ge=0, strict=True)
    hours: list[SimulationHour] = Field(min_length=1, max_length=24)


@router.post("/api/simulation/occupancy", dependencies=[Depends(require_sensor), Depends(simulation.require_enabled)])
def record_simulation_hours(payload: SimulationOccupancy):
    now, epoch = simulation.clock_and_epoch()
    if payload.simulationEpoch != epoch:
        raise HTTPException(409, "Simulation clock changed.")
    profile = get_profile()
    today = now.astimezone(profile.zone).date().isoformat()
    valid = {
        (start, end) for day, _, start, end in service_buckets(profile, now) if day == today and end <= clock.iso(now)
    }
    hours = [(epoch, clock.iso(row.start), clock.iso(row.through), row.peakPeople) for row in payload.hours]
    if any((start, end) not in valid for _, start, end, _ in hours):
        raise HTTPException(400, "Submit completed service hours in the current simulation day.")
    with connection() as db:
        db.executemany(
            """INSERT INTO simulation_occupancy_hours (simulation_epoch, start_at, through_at, peak_people)
               VALUES (?, ?, ?, ?) ON CONFLICT(simulation_epoch, start_at) DO NOTHING""",
            hours,
        )
    return {"recorded": True}
