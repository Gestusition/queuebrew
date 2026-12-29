"""Service hours from the profile, the quiet 1/1 suggestion, and the first-day pace fit."""

import json
import os
import random
import tempfile
import unittest
from datetime import date
from pathlib import Path

os.environ.setdefault("SQLITE_PATH", str(Path(tempfile.gettempdir()) / "queuebrew-unit-unused.sqlite3"))

import numpy as np
import pace
import staffing
import wait_model
from cafeteria import DEFAULTS_PATH, Profile

DAY = date(2026, 11, 16)


def profile(**changes) -> Profile:
    return Profile.model_validate({**json.loads(DEFAULTS_PATH.read_text(encoding="utf-8")), **changes})


def busy_day(speed: float, missed: float = 0.0, start: float = 0.0, seed: int = 1) -> tuple[list[float], list[float]]:
    """Minutes after opening: a line that stays full, and its presses at the main dish's pace times `speed`."""
    generator = random.Random(seed)
    entries = [index / 6 for index in range(600)]
    moment, presses = 1.2, []
    while moment < 90:
        moment += generator.gammavariate(9, 19.26 / 60 / speed / 9)
        if generator.random() >= missed and moment >= start:
            presses.append(moment)
    return entries, presses


class ServiceWindowTest(unittest.TestCase):
    def estimate(self, opening: str, closing: str, minute: float, entries: list[float]) -> dict:
        settings = profile(openTime=opening, closeTime=closing)
        window = wait_model.service_window(settings)
        means = settings.service_seconds()
        sched = wait_model.schedule([], settings.usual_staff(), means, window)
        return wait_model.estimate(
            window.open + minute, [window.open + entry for entry in entries], sched, means, window
        )

    def test_moving_the_service_keeps_the_trained_estimate(self):
        entries = [index / 5 for index in range(300)]
        usual = self.estimate("11:30", "15:00", 60, entries)
        self.assertEqual(usual["basis"], "learned")
        self.assertGreater(usual["waitMinutes"], 5)
        for hours in (("07:00", "10:30"), ("17:30", "21:00")):
            self.assertEqual(self.estimate(*hours, 60, entries), usual)

    def test_the_default_hours_match_the_reference_estimates(self):
        # Recorded from the version with fixed 11:30 to 15:00 hours.
        for minute, count, expected in REFERENCE:
            self.assertEqual(self.estimate("11:30", "15:00", minute, spread(minute, count))["waitMinutes"], expected)

    def test_a_long_day_uses_the_fluid_estimate_until_closing(self):
        for minute in (30, 300, 535):
            result = self.estimate("09:00", "18:00", minute, [minute - 15 + index * 0.15 for index in range(100)])
            self.assertEqual(result["basis"], "fluid")
            self.assertEqual(result["waitMinutes"], result["fluidWaitMinutes"])
            self.assertGreater(result["waitMinutes"], 10)
            self.assertEqual(result["outOfRange"], [])


class NeededNowTest(unittest.TestCase):
    def needed(self, settings: Profile, now: float, recent: int) -> dict | None:
        opening = wait_model.service_window(settings).open
        earlier = [opening + index for index in range(12)]
        latest = [now - 14.5 + index * 14 / max(recent, 1) for index in range(recent)]
        return staffing.needed_now(settings, "live", DAY, earlier + latest, now, [], settings.service_seconds())

    def test_a_quiet_quarter_hour_needs_one_person_at_each_station(self):
        for settings, now in ((profile(), 840.1), (profile(openTime="09:00", closeTime="18:00"), 990.1)):
            quiet, normal = self.needed(settings, now, 7), self.needed(settings, now, 8)
            self.assertEqual((quiet["serving"], quiet["payment"]), (1, 1))
            self.assertEqual((normal["serving"], normal["payment"]), (2, 1))

    def test_nothing_is_suggested_outside_the_service_hours(self):
        self.assertIsNone(self.needed(profile(), 900.0, 7))
        self.assertIsNotNone(self.needed(profile(closeTime="18:00"), 900.0, 7))

    def test_the_plan_covers_every_half_hour_of_the_service(self):
        slots = staffing.slots(profile(openTime="09:00", closeTime="18:00"))
        self.assertEqual((slots[0][0], slots[-1][1], len(slots)), (540, 1080, 18))


class FirstDayPaceTest(unittest.TestCase):
    def fit(self, **day) -> float | None:
        settings = profile()
        window = wait_model.service_window(settings)
        means = settings.service_seconds()
        entries, presses = busy_day(**day)
        return pace.fit_rhythm(
            [window.open + minute for minute in entries],
            [window.open + minute for minute in presses],
            wait_model.schedule([], settings.usual_staff(), means, window),
            means,
            window.open + 90,
            window,
        )

    def test_the_press_rhythm_gives_the_pace(self):
        for speed in (0.75, 1.0, 1.25):
            self.assertAlmostEqual(self.fit(speed=speed), speed, delta=0.08)

    def test_missed_and_late_presses_hardly_change_it(self):
        self.assertAlmostEqual(self.fit(speed=0.75, missed=0.05), 0.75, delta=0.08)
        self.assertAlmostEqual(self.fit(speed=0.75, start=45), 0.75, delta=0.08)

    def test_a_group_counts_as_its_people(self):
        settings = profile()
        window = wait_model.service_window(settings)
        means = settings.service_seconds()
        entries, presses = busy_day(speed=1.0)
        grouped = [presses[index | 1] for index in range(len(presses) - 1)]
        factor = pace.fit_rhythm(
            [window.open + minute for minute in entries],
            [window.open + minute for minute in grouped],
            wait_model.schedule([], settings.usual_staff(), means, window),
            means,
            window.open + 90,
            window,
        )
        self.assertAlmostEqual(factor, 1.0, delta=0.08)

    def test_too_few_presses_or_a_quiet_line_give_no_pace(self):
        self.assertIsNone(self.fit(speed=1.0, start=86))
        settings = profile()
        window = wait_model.service_window(settings)
        means = settings.service_seconds()
        quiet = [window.open + 3.0 * index for index in range(30)]
        sched = wait_model.schedule([], settings.usual_staff(), means, window)
        presses = [minute + 1.2 for minute in quiet]
        self.assertIsNone(pace.fit_rhythm(quiet, presses, sched, means, window.open + 90, window))


def spread(minute: float, count: int) -> list[float]:
    return np.linspace(0, minute, count, endpoint=False).tolist()


# (minutes after opening, evenly spread entries so far, estimated wait)
REFERENCE = [(10, 20, 0.0), (30, 100, 2.4), (60, 250, 20.9), (120, 400, 9.3), (200, 480, 0.1)]


if __name__ == "__main__":
    unittest.main()
