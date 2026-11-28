"""Virtual QueueBrew circuit for simulation mode.

It stands in for the Arduino and its two HC-SR04 sensors. Customers arrive with a
time-varying Poisson process shaped by the cafeteria profile, pass the service
stations in order (for example soup and rice, main dish, payment), and leave. The
entrance sensor reports each arrival and the exit sensor reports each departure,
with configurable missed and double counts. When a customer leaves the last station
(the register), the circuit also records a payment, as staff would with "Payment done";
payments are not affected by the sensor miss and double-count rates. Arrival shares, weekday demand, wet
dish share, and station staffing come from the cafeteria profile, whose defaults
follow the Industrial Engineering hand-off (Arena-style discrete-event model).
"""

import heapq
import itertools
import random
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
GAMMA_SHAPE = 4.0  # Service-time coefficient of variation 0.5: steadier than exponential.


def minutes_of(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


@dataclass
class Station:
    name: str
    servers: int
    service_seconds: float
    wet_service_seconds: float | None
    busy: int = 0
    queue: deque = field(default_factory=deque)


@dataclass
class Customer:
    wet: bool
    station: int = 0


class VirtualCircuit:
    def __init__(self, profile: dict, seed: int | None = None):
        self.random = random.Random(seed)
        self.sequence = itertools.count()
        self.events: list = []
        self.clock: datetime | None = None
        self.in_system: set[int] = set()
        self.customers: dict[int, Customer] = {}
        # Register payment times (party size 1) not yet taken by the bridge.
        self.payments: list[datetime] = []
        self.apply_profile(profile)

    def apply_profile(self, profile: dict) -> None:
        """Update demand and staffing; customers already in line keep their place."""
        self.profile = profile
        self.zone = ZoneInfo(profile["timezone"])
        old = {station.name: station for station in getattr(self, "stations", [])}
        self.stations = []
        for item in profile["stations"]:
            station = Station(item["name"], int(item["servers"]), float(item["serviceSeconds"]), item["wetServiceSeconds"])
            if item["name"] in old:
                station.busy, station.queue = old[item["name"]].busy, old[item["name"]].queue
            self.stations.append(station)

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
        return max(customers * item["weight"] / total / ((minutes_of(item["end"]) - minutes_of(item["start"])) * 60)
                   for item in intervals)

    def next_arrival(self, after: datetime) -> datetime | None:
        """Thinning: draw at the day's peak rate and keep each draw with probability rate/peak."""
        moment = after
        for _ in range(100000):
            local = moment.astimezone(self.zone)
            peak = self.peak_rate(moment)
            day_end = (local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).astimezone(self.zone)
            if peak <= 0:
                moment = day_end
                continue
            moment = moment + timedelta(seconds=self.random.expovariate(peak))
            if moment >= day_end:
                continue
            if self.random.random() < self.rate_per_second(moment) / peak:
                return moment
        return None

    # Engine -----------------------------------------------------------------------------

    def schedule(self, moment: datetime, kind: str, customer: int | None = None, station: int | None = None) -> None:
        heapq.heappush(self.events, (moment, next(self.sequence), kind, customer, station))

    def reset(self, start: datetime) -> None:
        self.events.clear()
        self.in_system.clear()
        self.customers.clear()
        for station in self.stations:
            station.busy = 0
            station.queue.clear()
        self.clock = start
        arrival = self.next_arrival(start)
        if arrival is not None:
            self.schedule(arrival, "arrival")

    def service_time(self, station: Station, customer: Customer) -> float:
        mean = station.wet_service_seconds if customer.wet and station.wet_service_seconds else station.service_seconds
        return self.random.gammavariate(GAMMA_SHAPE, mean / GAMMA_SHAPE)

    def start_service(self, moment: datetime, index: int, customer_id: int) -> None:
        station = self.stations[index]
        station.busy += 1
        seconds = self.service_time(station, self.customers[customer_id])
        self.schedule(moment + timedelta(seconds=seconds), "done", customer_id, index)

    def enter_station(self, moment: datetime, index: int, customer_id: int) -> None:
        station = self.stations[index]
        self.customers[customer_id].station = index
        if station.busy < station.servers:
            self.start_service(moment, index, customer_id)
        else:
            station.queue.append(customer_id)

    def sensor(self, moment: datetime, arrivals: int, departures: int) -> list[tuple[datetime, int, int]]:
        roll = self.random.random()
        if roll < self.profile["sensorMissRate"]:
            return []
        if roll < self.profile["sensorMissRate"] + self.profile["sensorDoubleCountRate"]:
            return [(moment, arrivals, departures), (moment, arrivals, departures)]
        return [(moment, arrivals, departures)]

    def advance(self, until: datetime) -> list[tuple[datetime, int, int]]:
        """Process events up to `until` and return (time, arrivals, departures) sensor readings."""
        readings: list[tuple[datetime, int, int]] = []
        while self.events and self.events[0][0] <= until:
            moment, _, kind, customer_id, index = heapq.heappop(self.events)
            if kind == "arrival":
                customer_id = next(self.sequence)
                self.customers[customer_id] = Customer(wet=self.random.random() < self.profile["wetShare"])
                self.in_system.add(customer_id)
                readings += self.sensor(moment, 1, 0)
                self.enter_station(moment, 0, customer_id)
                following = self.next_arrival(moment)
                if following is not None:
                    self.schedule(following, "arrival")
            else:
                station = self.stations[index] if index < len(self.stations) else None
                if station is not None:
                    station.busy = max(0, station.busy - 1)
                    if station.queue:
                        self.start_service(moment, index, station.queue.popleft())
                if index + 1 < len(self.stations):
                    self.enter_station(moment, index + 1, customer_id)
                else:
                    self.in_system.discard(customer_id)
                    self.customers.pop(customer_id, None)
                    self.payments.append(moment)
                    readings += self.sensor(moment, 0, 1)
        self.clock = max(self.clock or until, until)
        return readings

    def close_day(self, moment: datetime) -> list[tuple[datetime, int, int]]:
        """Everyone still inside leaves when the day ends or the clock jumps."""
        readings = [(moment, 0, 1) for _ in self.in_system]
        self.reset(moment)
        return readings

    def take_payments(self) -> list[datetime]:
        """Return and clear the payments recorded since the last call."""
        payments, self.payments = self.payments, []
        return payments

    @property
    def people_inside(self) -> int:
        return len(self.in_system)
