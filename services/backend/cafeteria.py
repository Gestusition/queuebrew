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


class Station(BaseModel):
    """One station of the serving line."""

    model_config = ConfigDict(extra="forbid")
    id: Literal["soup", "main", "payment"]
    name: str = Field(min_length=1, max_length=40)
    serviceSeconds: float = Field(gt=0, le=600)
    serviceSdSeconds: float = Field(ge=0, le=600)
    # Staff serving here when the day's shift plan has no row for the time.
    staff: int = Field(ge=1, le=6, strict=True)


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
    # The wait model has these three stations, in this order.
    stations: list[Station] = Field(min_length=3, max_length=3)
    waitAlertMinutes: float = Field(gt=0, le=180)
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
        if [station.id for station in self.stations] != ["soup", "main", "payment"]:
            raise ValueError("Stations must be soup, main, and payment, in that order")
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

    def service_seconds(self) -> list[float]:
        return [station.serviceSeconds for station in self.stations]

    def usual_staff(self) -> list[int]:
        return [station.staff for station in self.stations]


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
