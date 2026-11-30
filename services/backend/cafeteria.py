"""Cafeteria profile: site-specific operating values stored in SQLite and edited by admins."""

import json
import re
from itertools import pairwise
from pathlib import Path
from threading import Lock
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from database import connection, utc_now
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULTS_PATH = Path(__file__).with_name("cafeteria.default.json")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d\Z")


def minutes_of(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


class Period(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=40)
    startHour: int = Field(ge=0, le=23)
    endHour: int = Field(ge=1, le=24)

    @model_validator(mode="after")
    def ordered(self):
        if self.endHour <= self.startHour:
            raise ValueError("Period end must be after its start")
        return self


class ArrivalInterval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: str
    end: str
    weight: float = Field(ge=0, le=100000)

    @field_validator("start", "end")
    @classmethod
    def clock(cls, value: str) -> str:
        if not CLOCK.fullmatch(value):
            raise ValueError("Use HH:MM")
        return value

    @model_validator(mode="after")
    def ordered(self):
        if minutes_of(self.end) <= minutes_of(self.start):
            raise ValueError("Interval end must be after its start")
        return self


class Task(BaseModel):
    """One item every customer gets at a station, with its measured service time."""

    model_config = ConfigDict(extra="forbid")
    id: Literal["soup", "side", "main", "payment"]
    name: str = Field(min_length=1, max_length=40)
    seconds: float = Field(gt=0, le=600)
    sdSeconds: float = Field(ge=0, le=600)


class Station(BaseModel):
    """A station of the line: the serving counter, or the register."""

    model_config = ConfigDict(extra="forbid")
    id: Literal["serving", "payment"]
    name: str = Field(min_length=1, max_length=40)
    # Staff working here when the day's shift plan has no row for the time.
    staff: int = Field(ge=1, le=6, strict=True)
    tasks: list[Task] = Field(min_length=1, max_length=3)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    timezone: str
    # Service opens and closes at these local times (HH:MM).
    openTime: str
    closeTime: str
    periods: list[Period] = Field(min_length=1, max_length=8)
    arrivalIntervals: list[ArrivalInterval] = Field(min_length=1, max_length=48)
    dailyCustomers: dict[str, int]
    # The serving counter (soup and side dish, then the main dish and sides) and the register.
    stations: list[Station] = Field(min_length=2, max_length=2)
    waitAlertMinutes: float = Field(gt=0, le=180)
    # Walk from the door sensor to the end of the line; it is neither queueing nor service.
    walkSeconds: float = Field(default=20.0, ge=0, le=300)
    # Suggest each day's shift plan from the expected customers (staffing.py).
    autoStaffing: bool = True
    # Replace the expected customers and the arrival pattern with measured door counts when there are some.
    autoDailyCustomers: bool = True
    autoArrivalPattern: bool = True
    sensorMissRate: float = Field(ge=0, le=0.5)
    sensorDoubleCountRate: float = Field(ge=0, le=0.5)

    @field_validator("openTime", "closeTime")
    @classmethod
    def clock_time(cls, value: str) -> str:
        if not CLOCK.fullmatch(value):
            raise ValueError("Use HH:MM")
        return value

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Unknown time zone") from error
        return value

    @field_validator("dailyCustomers")
    @classmethod
    def every_weekday(cls, value: dict[str, int]) -> dict[str, int]:
        if set(value) != set(WEEKDAYS) or any(not 0 <= count <= 100000 for count in value.values()):
            raise ValueError("Give a customer count from 0 to 100000 for every weekday")
        return {day: value[day] for day in WEEKDAYS}

    @model_validator(mode="after")
    def consistent(self):
        if minutes_of(self.closeTime) <= minutes_of(self.openTime):
            raise ValueError("Closing time must be after opening time")
        layout = [(station.id, [task.id for task in station.tasks]) for station in self.stations]
        if layout != [("serving", ["soup", "side", "main"]), ("payment", ["payment"])]:
            raise ValueError(
                "Stations must be the serving counter (soup, side dish, then main dish) and payment, in that order"
            )
        intervals = sorted(self.arrivalIntervals, key=lambda item: minutes_of(item.start))
        for previous, current in pairwise(intervals):
            if minutes_of(current.start) < minutes_of(previous.end):
                raise ValueError("Arrival intervals must not overlap")
        if sum(item.weight for item in intervals) <= 0:
            raise ValueError("At least one arrival interval needs a positive weight")
        self.arrivalIntervals = intervals
        return self

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def tasks(self) -> list[Task]:
        return [task for station in self.stations for task in station.tasks]

    def service_seconds(self) -> list[float]:
        """Mean seconds of the wait model's three steps: soup and side dish (served by the same
        person, so their times add up), main dish, and payment."""
        seconds = {task.id: task.seconds for task in self.tasks()}
        return [seconds["soup"] + seconds["side"], seconds["main"], seconds["payment"]]

    def usual_staff(self) -> dict[str, int]:
        return {station.id: station.staff for station in self.stations}


_lock = Lock()
_cached: Profile | None = None


def default_profile() -> Profile:
    return Profile.model_validate(json.loads(DEFAULTS_PATH.read_text(encoding="utf-8")))


def get_profile() -> Profile:
    global _cached
    with _lock:
        if _cached is not None:
            return _cached
    with connection() as db:
        row = db.execute("SELECT value FROM settings WHERE key = 'cafeteria'").fetchone()
    profile = default_profile()
    if row is not None:
        try:
            profile = Profile.model_validate(json.loads(row["value"]))
        except ValueError as error:
            print(f"Stored cafeteria profile is invalid; using defaults: {error}", flush=True)
    with _lock:
        _cached = profile
    return profile


def save_profile(profile: Profile, updated_by: str | None) -> Profile:
    global _cached
    with connection() as db:
        db.execute(
            """INSERT INTO settings(key, value, updated_at, updated_by) VALUES ('cafeteria', ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                 updated_at = excluded.updated_at, updated_by = excluded.updated_by""",
            (profile.model_dump_json(), utc_now(), updated_by),
        )
    with _lock:
        _cached = profile
    return profile


def reset_cache() -> None:
    global _cached
    with _lock:
        _cached = None
