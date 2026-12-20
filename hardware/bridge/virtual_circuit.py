"""Virtual QueueBrew circuit for simulation mode.

It stands in for the Arduino and the door counter. Customers arrive with a time-varying
Poisson process shaped by the cafeteria profile, and the door sensor reports each entry, with
configurable missed and double counts. Everyone who enters joins the line, as the wait model
assumes: the serving counter (soup and side dish, then the main dish and sides) and the register.
When a customer leaves the register, the circuit records a payment, as staff would with
"Payment done"; payments are not affected by the sensor error rates. Exits through the door are
not simulated: the wait model does not use them.

Each step's service time is gamma distributed with the profile's measured mean and standard
deviation. The serving counter and the register have their usual staff from the profile,
except where the simulated day's shift plan says otherwise; a staff member who goes off shift
finishes the current customer. The counter's staff are split between soup and side dish and the
main dish the way the API's wait model splits them; one person alone serves each customer both
steps in turn.
"""

import heapq
import itertools
import random
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def minutes_of(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


class ProfileError(ValueError):
    """The API's cafeteria profile is not in the shape the circuit needs."""


def split_serving(staff: int, soup_seconds: float, main_seconds: float) -> tuple[int, int]:
    """Staff at soup and side dish and at the main dish; each extra person goes where the counter is slowest."""
    soup, main = 1, 1
    for _ in range(staff - 2):
        if soup / soup_seconds <= main / main_seconds:
            soup += 1
        else:
            main += 1
    return soup, main


@dataclass
class Step:
    """Soup and side dish, main dish, or payment, with the people serving it now.

    `items` are (mean, standard deviation) seconds of what each customer gets at this step; the
    person serving soup also serves the side dish, so those two items share a step.
    """

    id: str
    items: list
    staff: int = 1
    busy: int = 0
    queue: deque = field(default_factory=deque)
    # A lone counter worker serves soup and the main dish in one go; the main dish step is then skipped.
    combined_with: "Step | None" = None
    skipped: bool = False

    @property
    def mean_seconds(self) -> float:
        return sum(mean for mean, _ in self.items)


class VirtualCircuit:
    def __init__(self, profile: dict, seed: int | None = None):
        self.random = random.Random(seed)
        self.exit_random = random.Random(None if seed is None else seed + 10_000)
        self.sequence = itertools.count()
        self.events: list = []
        self.clock: datetime | None = None
        self.in_line: set[int] = set()
        self.plan: list[dict] = []
        self.usual_staff: dict[str, int] = {}
        # Register payment and door exit times not yet taken by the bridge.
        self.payments: list[datetime] = []
        self.exits: list[datetime] = []
        self.occupancy_hours: list[dict] = []
        self.occupancy_start: datetime | None = None
        self.occupancy_end: datetime | None = None
        self.people_inside = 0
        self.occupancy_peak = 0
        self.occupancy_complete = False
        self.apply_profile(profile)

    def apply_profile(self, profile: dict) -> None:
        """Update demand and service times; customers already in line keep their place.

        Raises ProfileError, leaving the circuit unchanged, when the profile lacks a field the
        circuit needs (for example an API from before the current schema is still running).
        """
        try:
            zone = ZoneInfo(profile["timezone"])
            usual = {station["id"]: int(station["staff"]) for station in profile["stations"]}
            items = {
                task["id"]: (float(task["seconds"]), float(task["sdSeconds"]))
                for station in profile["stations"]
                for task in station["tasks"]
            }
            if set(items) != {"soup", "side", "main", "payment"} or set(usual) != {"serving", "payment"}:
                raise ValueError("serving counter (soup, side dish, main dish) and payment")
            steps = [
                Step("soup", [items["soup"], items["side"]]),
                Step("main", [items["main"]]),
                Step("payment", [items["payment"]]),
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
        old = {step.id: step for step in getattr(self, "steps", [])}
        for step in steps:
            if step.id in old:
                previous = old[step.id]
                step.staff, step.busy, step.queue = previous.staff, previous.busy, previous.queue
        self.profile, self.zone, self.steps, self.usual_staff = profile, zone, steps, usual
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

    def staff_at(self, station: str, moment: datetime) -> int:
        """People at the serving counter or the register at `moment`."""
        local = moment.astimezone(self.zone)
        minute = local.hour * 60 + local.minute + local.second / 60
        for row in self.plan:
            if row["station"] == station and minutes_of(row["start"]) <= minute < minutes_of(row["end"]):
                return int(row["staff"])
        return self.usual_staff[station]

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
        soup, main, payment = self.steps
        serving = self.staff_at("serving", moment)
        alone = serving <= 1
        soup.combined_with, main.skipped = (main if alone else None), alone
        soup.staff, main.staff = (1, 1) if alone else split_serving(serving, soup.mean_seconds, main.mean_seconds)
        payment.staff = self.staff_at("payment", moment)
        for index, step in enumerate(self.steps):
            while step.queue and (step.skipped or step.busy < step.staff):
                self.start_service(moment, index, step.queue.popleft())

    # Engine -----------------------------------------------------------------------------

    def schedule(self, moment: datetime, kind: str, customer: int | None = None, station: int | None = None) -> None:
        heapq.heappush(self.events, (moment, next(self.sequence), kind, customer, station))

    def reset(self, start: datetime) -> None:
        self.events.clear()
        self.in_line.clear()
        for step in self.steps:
            step.busy = 0
            step.queue.clear()
        self.clock = start
        self.people_inside = 0
        self.occupancy_peak = 0
        self.occupancy_hours.clear()
        local = start.astimezone(self.zone)
        opening = datetime.combine(local.date(), time.fromisoformat(self.profile["openTime"]), self.zone)
        self.occupancy_start = max(opening, local.replace(minute=0, second=0, microsecond=0))
        self.occupancy_complete = local <= self.occupancy_start
        self.set_occupancy_end()
        self.set_plan([])
        arrival = self.next_arrival(start)
        if arrival is not None:
            self.schedule(arrival, "arrival")

    def set_occupancy_end(self) -> None:
        start = self.occupancy_start
        if start is None:
            return
        closing = datetime.combine(start.date(), time.fromisoformat(self.profile["closeTime"]), self.zone)
        following_hour = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        self.occupancy_end = min(closing, following_hour) if start < closing else None

    def advance_occupancy_hours(self, until: datetime) -> None:
        while self.occupancy_end is not None and self.occupancy_end <= until:
            start = self.occupancy_start
            if self.occupancy_complete and start is not None and start.timestamp() < self.occupancy_end.timestamp():
                self.occupancy_hours.append(
                    {
                        "start": start.isoformat(),
                        "through": self.occupancy_end.isoformat(),
                        "peakPeople": self.occupancy_peak,
                    }
                )
            self.occupancy_start = self.occupancy_end
            self.occupancy_complete = True
            self.occupancy_peak = self.people_inside
            self.set_occupancy_end()

    def take_occupancy_hours(self) -> list[dict]:
        hours, self.occupancy_hours = self.occupancy_hours, []
        return hours

    def sample(self, mean: float, sd: float) -> float:
        if sd <= 0:
            return mean
        shape = (mean / sd) ** 2
        return self.random.gammavariate(shape, mean / shape)

    def service_time(self, step: Step) -> float:
        if step.skipped:
            return 0.0
        parts = step.items + (step.combined_with.items if step.combined_with is not None else [])
        return sum(self.sample(mean, sd) for mean, sd in parts)

    def start_service(self, moment: datetime, index: int, customer_id: int) -> None:
        step = self.steps[index]
        step.busy += 1
        self.schedule(moment + timedelta(seconds=self.service_time(step)), "done", customer_id, index)

    def enter_station(self, moment: datetime, index: int, customer_id: int) -> None:
        step = self.steps[index]
        if step.skipped or step.busy < step.staff:
            self.start_service(moment, index, customer_id)
        else:
            step.queue.append(customer_id)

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
            self.advance_occupancy_hours(moment)
            if kind == "arrival":
                self.people_inside += 1
                self.occupancy_peak = max(self.occupancy_peak, self.people_inside)
                customer_id = next(self.sequence)
                self.in_line.add(customer_id)
                entries += self.sensor(moment)
                # Customers walk from the door sensor to the end of the line before queueing.
                walk = float(self.profile.get("walkSeconds", 0.0))
                if walk > 0:
                    self.schedule(moment + timedelta(seconds=walk), "walk", customer_id)
                else:
                    self.enter_station(moment, 0, customer_id)
                following = self.next_arrival(moment)
                if following is not None:
                    self.schedule(following, "arrival")
            elif kind == "walk":
                self.enter_station(moment, 0, customer_id)
            elif kind == "exit":
                self.people_inside -= 1
                self.exits.append(moment)
            elif kind == "shift":
                self.restaff(moment)
            else:
                step = self.steps[index]
                step.busy = max(0, step.busy - 1)
                if step.queue and (step.skipped or step.busy < step.staff):
                    self.start_service(moment, index, step.queue.popleft())
                if index + 1 < len(self.steps):
                    self.enter_station(moment, index + 1, customer_id)
                else:
                    self.in_line.discard(customer_id)
                    self.payments.append(moment)
                    # Customers leave through the door after eating; exits are door counts only.
                    eat_seconds = max(300.0, self.exit_random.gammavariate(16.0, 75.0))
                    self.schedule(moment + timedelta(seconds=eat_seconds), "exit", customer_id)
        self.advance_occupancy_hours(until)
        self.clock = max(self.clock or until, until)
        return entries

    def take_payments(self) -> list[datetime]:
        """Return and clear the payments recorded since the last call."""
        payments, self.payments = self.payments, []
        return payments

    def take_exits(self) -> list[datetime]:
        """Return and clear the door exits recorded since the last call."""
        exits, self.exits = self.exits, []
        return exits

    @property
    def people_in_line(self) -> int:
        return len(self.in_line)
