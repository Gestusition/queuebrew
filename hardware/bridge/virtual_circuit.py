"""Virtual QueueBrew circuit for simulation mode.

It stands in for the Arduino and the door counter. Customers arrive with a time-varying
Poisson process shaped by the cafeteria profile, and the door sensor reports each entry, with
configurable missed and double counts. Everyone who enters joins the serving line (soup and
rice, main dish, payment), as the wait model assumes. When a customer leaves the register,
the circuit records a payment, as staff would with "Payment done"; payments are not affected
by the sensor error rates. Exits through the door are not simulated: the wait model does not
use them. Station service times are gamma distributed with the profile's measured mean and
standard deviation. Each station has its usual staff from the profile, except where the
simulated day's shift plan says otherwise; a staff member who goes off shift finishes the
current customer.
"""

import heapq
import itertools
import random
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def minutes_of(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


class ProfileError(ValueError):
    """The API's cafeteria profile is not in the shape the circuit needs."""


@dataclass
class Station:
    id: str
    service_seconds: float
    service_sd_seconds: float
    usual_staff: int = 1
    staff: int = 1
    busy: int = 0
    queue: deque = field(default_factory=deque)


class VirtualCircuit:
    def __init__(self, profile: dict, seed: int | None = None):
        self.random = random.Random(seed)
        self.sequence = itertools.count()
        self.events: list = []
        self.clock: datetime | None = None
        self.in_line: set[int] = set()
        self.plan: list[dict] = []
        # Register payment times (party size 1) not yet taken by the bridge.
        self.payments: list[datetime] = []
        self.apply_profile(profile)

    def apply_profile(self, profile: dict) -> None:
        """Update demand and service times; customers already in line keep their place.

        Raises ProfileError, leaving the circuit unchanged, when the profile lacks a field the
        circuit needs (for example an API from before the current schema is still running).
        """
        try:
            zone = ZoneInfo(profile["timezone"])
            stations = [
                Station(item["id"], float(item["serviceSeconds"]), float(item["serviceSdSeconds"]), int(item["staff"]))
                for item in profile["stations"]
            ]
            missing = [
                key
                for key in ("dailyCustomers", "arrivalIntervals", "sensorMissRate", "sensorDoubleCountRate")
                if key not in profile
            ]
            if missing:
                raise KeyError(missing[0])
        except (KeyError, TypeError, ValueError) as error:
            raise ProfileError(f"the cafeteria profile has no usable {error}") from error
        old = {station.id: station for station in getattr(self, "stations", [])}
        for station in stations:
            if station.id in old:
                previous = old[station.id]
                station.staff, station.busy, station.queue = previous.staff, previous.busy, previous.queue
        self.profile, self.zone, self.stations = profile, zone, stations
        if self.clock is not None:
            self.restaff(self.clock)

    # Demand -----------------------------------------------------------------------------

    def rate_per_second(self, moment: datetime) -> float:
        local = moment.astimezone(self.zone)
        customers = self.profile["dailyCustomers"][WEEKDAYS[local.weekday()]]
        intervals = self.profile["arrivalIntervals"]
        total = sum(item["weight"] for item in intervals)
        if customers <= 0 or total <= 0:
            return 0.0
        minute = local.hour * 60 + local.minute + local.second / 60
        for item in intervals:
            start, end = minutes_of(item["start"]), minutes_of(item["end"])
            if start <= minute < end:
                return customers * item["weight"] / total / ((end - start) * 60)
        return 0.0

    def peak_rate(self, moment: datetime) -> float:
        local = moment.astimezone(self.zone)
        customers = self.profile["dailyCustomers"][WEEKDAYS[local.weekday()]]
        intervals = self.profile["arrivalIntervals"]
        total = sum(item["weight"] for item in intervals)
        if customers <= 0 or total <= 0:
            return 0.0
        return max(
            customers * item["weight"] / total / ((minutes_of(item["end"]) - minutes_of(item["start"])) * 60)
            for item in intervals
        )

    def next_arrival(self, after: datetime) -> datetime | None:
        """Thinning: draw at the day's peak rate and keep each draw with probability rate/peak."""
        moment = after
        for _ in range(100000):
            local = moment.astimezone(self.zone)
            peak = self.peak_rate(moment)
            day_end = (local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).astimezone(
                self.zone
            )
            if peak <= 0:
                moment = day_end
                continue
            moment = moment + timedelta(seconds=self.random.expovariate(peak))
            if moment >= day_end:
                continue
            if self.random.random() < self.rate_per_second(moment) / peak:
                return moment
        return None

    # Shift plan -------------------------------------------------------------------------

    def staff_at(self, station: Station, moment: datetime) -> int:
        local = moment.astimezone(self.zone)
        minute = local.hour * 60 + local.minute + local.second / 60
        for row in self.plan:
            if row["station"] == station.id and minutes_of(row["start"]) <= minute < minutes_of(row["end"]):
                return int(row["staff"])
        return station.usual_staff

    def set_plan(self, rows: list[dict]) -> None:
        """Staff the stations from the shift plan of the day the circuit clock is on."""
        self.plan = list(rows)
        if self.clock is None:
            return
        self.restaff(self.clock)
        midnight = self.clock.astimezone(self.zone).replace(hour=0, minute=0, second=0, microsecond=0)
        changes = {midnight + timedelta(minutes=minutes_of(row[key])) for row in self.plan for key in ("start", "end")}
        for moment in sorted(changes):
            if moment > self.clock:
                self.schedule(moment, "shift")

    def restaff(self, moment: datetime) -> None:
        for index, station in enumerate(self.stations):
            station.staff = self.staff_at(station, moment)
            while station.queue and station.busy < station.staff:
                self.start_service(moment, index, station.queue.popleft())

    # Engine -----------------------------------------------------------------------------

    def schedule(self, moment: datetime, kind: str, customer: int | None = None, station: int | None = None) -> None:
        heapq.heappush(self.events, (moment, next(self.sequence), kind, customer, station))

    def reset(self, start: datetime) -> None:
        self.events.clear()
        self.in_line.clear()
        for station in self.stations:
            station.busy = 0
            station.queue.clear()
        self.clock = start
        self.set_plan([])
        arrival = self.next_arrival(start)
        if arrival is not None:
            self.schedule(arrival, "arrival")

    def service_time(self, station: Station) -> float:
        mean, sd = station.service_seconds, station.service_sd_seconds
        if sd <= 0:
            return mean
        shape = (mean / sd) ** 2
        return self.random.gammavariate(shape, mean / shape)

    def start_service(self, moment: datetime, index: int, customer_id: int) -> None:
        station = self.stations[index]
        station.busy += 1
        self.schedule(moment + timedelta(seconds=self.service_time(station)), "done", customer_id, index)

    def enter_station(self, moment: datetime, index: int, customer_id: int) -> None:
        station = self.stations[index]
        if station.busy < station.staff:
            self.start_service(moment, index, customer_id)
        else:
            station.queue.append(customer_id)

    def sensor(self, moment: datetime) -> list[datetime]:
        roll = self.random.random()
        if roll < self.profile["sensorMissRate"]:
            return []
        if roll < self.profile["sensorMissRate"] + self.profile["sensorDoubleCountRate"]:
            return [moment, moment]
        return [moment]

    def advance(self, until: datetime) -> list[datetime]:
        """Process events up to `until` and return the door entries the sensor reported."""
        entries: list[datetime] = []
        while self.events and self.events[0][0] <= until:
            moment, _, kind, customer_id, index = heapq.heappop(self.events)
            if kind == "arrival":
                customer_id = next(self.sequence)
                self.in_line.add(customer_id)
                entries += self.sensor(moment)
                self.enter_station(moment, 0, customer_id)
                following = self.next_arrival(moment)
                if following is not None:
                    self.schedule(following, "arrival")
            elif kind == "shift":
                self.restaff(moment)
            else:
                station = self.stations[index] if index < len(self.stations) else None
                if station is not None:
                    station.busy = max(0, station.busy - 1)
                    if station.queue and station.busy < station.staff:
                        self.start_service(moment, index, station.queue.popleft())
                if index + 1 < len(self.stations):
                    self.enter_station(moment, index + 1, customer_id)
                else:
                    self.in_line.discard(customer_id)
                    self.payments.append(moment)
        self.clock = max(self.clock or until, until)
        return entries

    def take_payments(self) -> list[datetime]:
        """Return and clear the payments recorded since the last call."""
        payments, self.payments = self.payments, []
        return payments

    @property
    def people_in_line(self) -> int:
        return len(self.in_line)
