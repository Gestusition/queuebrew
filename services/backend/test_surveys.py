import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

import database
import surveys
from cafeteria import default_profile
from fastapi import HTTPException
from pydantic import ValidationError

ADMIN = {"email": "admin@queuebrew.test"}
STAFF = [{"email": f"survey-{index}@queuebrew.test"} for index in range(4)]
DAY = "2026-12-15"
CASES = [
    ([1, 5, 1, 5, 1, 5, 1, 5, 1, 5], 0),
    ([5, 1, 5, 1, 5, 1, 5, 1, 5, 1], 100),
    ([3] * 10, 50),
    ([4, 2, 5, 1, 3, 3, 4, 2, 5, 4], 72.5),
]


def seed_users() -> None:
    with database.connection() as db:
        db.executemany(
            "INSERT INTO users (email, role, created_at) VALUES (?, ?, ?)",
            [(ADMIN["email"], "admin", database.utc_now())]
            + [(user["email"], "staff", database.utc_now()) for user in STAFF],
        )


class SurveyTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(database, "DATABASE_PATH", self.directory / "surveys.sqlite3"))
        self.mode = self.enterContext(patch.object(surveys.datamode, "current_mode", return_value="live"))
        self.clock = self.enterContext(patch.object(surveys.clock, "now"))
        self.profile = self.enterContext(patch.object(surveys, "get_profile", return_value=default_profile()))
        self.set_clock(f"{DAY}T08:00:00+00:00")
        database.initialize_database()
        seed_users()

    def set_clock(self, moment: str):
        self.clock.return_value = datetime.fromisoformat(moment)

    def create(self, start: str = DAY, end: str = DAY):
        return surveys.create_round(surveys.RoundDates(startDate=start, endDate=end), ADMIN)

    def submit(self, round_id: int, user: dict = STAFF[0], answers: list[int] | None = None):
        return surveys.submit_response(
            surveys.ResponseInput(answers=[3] * 10 if answers is None else answers), round_id, user
        )

    def test_upgrade_existing_schema_and_reopen(self):
        old_migrations = self.directory / "old_migrations"
        old_migrations.mkdir()
        for migration in database.MIGRATIONS_PATH.glob("[0-9][0-9][0-9]_*.sql"):
            if migration.name[:3] <= "010":
                copyfile(migration, old_migrations / migration.name)
        with patch.object(database, "DATABASE_PATH", self.directory / "upgrade.sqlite3"):
            with patch.object(database, "MIGRATIONS_PATH", old_migrations):
                database.initialize_database()
                seed_users()
                with database.connection() as db:
                    self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name = 'sus_rounds'").fetchone())
                    db.execute("INSERT INTO payments (paid_at, mode, created_at) VALUES (?, 'live', ?)", (DAY, DAY))
            database.initialize_database()
            round_id = self.create().id
            self.submit(round_id)
            database.initialize_database()
            with database.connection() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 5)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM sus_responses").fetchone()[0], 1)
            self.assertEqual(surveys.list_rounds(ADMIN).rounds[0].aggregateScore, 50)

    def test_round_status_and_inclusive_local_dates(self):
        self.create(DAY, "2026-12-16")
        for instant, expected in (
            ("2026-12-14T20:59:59+00:00", "upcoming"),
            ("2026-12-14T21:00:00+00:00", "open"),
            ("2026-12-16T20:59:59+00:00", "open"),
            ("2026-12-16T21:00:00+00:00", "closed"),
        ):
            with self.subTest(instant=instant):
                self.set_clock(instant)
                self.assertEqual(surveys.list_rounds(ADMIN).rounds[0].status, expected)
                self.assertEqual(surveys.availability(STAFF[0]).available, expected == "open")

    def test_conflicting_dates_and_expected_mode(self):
        self.create()
        with self.assertRaises(HTTPException) as conflict:
            self.create("2026-12-14", DAY)
        self.assertEqual(conflict.exception.status_code, 409)
        self.create("2026-12-16", "2026-12-16")
        with self.assertRaises(HTTPException) as mode_changed:
            surveys.create_round(surveys.RoundDates(startDate=DAY, endDate=DAY), ADMIN, expected_mode="simulation")
        self.assertEqual(mode_changed.exception.status_code, 409)
        self.assertEqual(len(surveys.list_rounds(ADMIN).rounds), 2)

    def test_concurrent_overlapping_rounds(self):
        barrier = Barrier(2, timeout=5)

        def attempt():
            barrier.wait()
            try:
                self.create()
            except HTTPException as error:
                return error.status_code
            return 201

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: attempt(), range(2))), [201, 409])
        self.assertEqual(len(surveys.list_rounds(ADMIN).rounds), 1)

    def test_profile_hours_and_timezone_apply_to_availability_and_submit(self):
        self.profile.return_value = default_profile().model_copy(
            update={"timezone": "America/New_York", "openTime": "09:00", "closeTime": "10:30"}
        )
        round_id = self.create().id
        for instant, allowed in (
            (f"{DAY}T13:59:59+00:00", True),
            (f"{DAY}T14:00:00+00:00", False),
            (f"{DAY}T15:29:59+00:00", False),
            (f"{DAY}T15:30:00+00:00", True),
        ):
            with self.subTest(instant=instant):
                self.set_clock(instant)
                status = surveys.availability(STAFF[0])
                self.assertEqual(status.serviceDate, DAY)
                self.assertEqual(status.insideServiceHours, not allowed)
                self.assertEqual(status.available, allowed)
                if not allowed:
                    with self.assertRaises(HTTPException) as error:
                        self.submit(round_id)
                    self.assertEqual(error.exception.status_code, 409)
                    self.assertIn("service hours", error.exception.detail)
        self.assertTrue(self.submit(round_id)["submitted"])

    def test_submit_rejects_unknown_inactive_and_cross_mode_rounds(self):
        live_round = self.create().id
        closed = self.create("2026-12-12", "2026-12-14").id
        upcoming = self.create("2026-12-16", "2026-12-16").id
        for round_id, status in ((closed, 409), (upcoming, 409), (99999, 404)):
            with self.assertRaises(HTTPException) as error:
                self.submit(round_id)
            self.assertEqual(error.exception.status_code, status)
        self.mode.return_value = "simulation"
        with self.assertRaises(HTTPException) as wrong_mode:
            self.submit(live_round)
        self.assertEqual(wrong_mode.exception.status_code, 404)
        self.assertIsNone(surveys.availability(STAFF[0]).round)
        simulation_round = self.create().id
        self.submit(simulation_round)
        self.assertEqual([row.id for row in surveys.list_rounds(ADMIN).rounds], [simulation_round])
        self.mode.return_value = "live"
        self.assertEqual(surveys.availability(STAFF[0]).round.id, live_round)
        self.assertTrue(surveys.availability(STAFF[0]).available)
        self.assertEqual(sum(row.responseCount for row in surveys.list_rounds(ADMIN).rounds), 0)

    def test_concurrent_duplicate_and_independent_respondents(self):
        round_id = self.create().id
        barrier = Barrier(2, timeout=5)

        def attempt():
            barrier.wait()
            try:
                self.submit(round_id)
            except HTTPException as error:
                return error.status_code, error.detail
            return 201, ""

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(
                sorted(pool.map(lambda _: attempt(), range(2))),
                [
                    (201, ""),
                    (409, "Survey response already submitted"),
                ],
            )
        with database.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sus_responses").fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO sus_responses SELECT * FROM sus_responses")
        self.assertTrue(surveys.availability(STAFF[0]).round.hasResponded)
        self.assertTrue(surveys.availability(STAFF[1]).available)
        self.submit(round_id, STAFF[1])
        self.set_clock("2026-12-16T08:00:00+00:00")
        next_round = self.create("2026-12-16", "2026-12-16").id
        self.assertTrue(surveys.availability(STAFF[0]).available)
        self.submit(next_round)
        self.assertEqual([row.responseCount for row in surveys.list_rounds(ADMIN).rounds], [1, 2])

    def test_exact_scores_empty_and_aggregate_only_contract(self):
        round_id = self.create().id
        initial = surveys.list_rounds(ADMIN).model_dump()["rounds"][0]
        self.assertEqual(
            initial,
            {
                "id": round_id,
                "startDate": DAY,
                "endDate": DAY,
                "status": "open",
                "responseCount": 0,
                "aggregateScore": None,
            },
        )
        for index, ((answers, score), user) in enumerate(zip(CASES, STAFF, strict=True), start=1):
            self.submit(round_id, user, answers)
            row = surveys.list_rounds(ADMIN).rounds[0]
            self.assertEqual(row.responseCount, index)
            # Recover each synthetic contribution from the change in the total.
            previous = sum(value for _, value in CASES[: index - 1])
            self.assertEqual(row.aggregateScore * index - previous, score)
        self.assertEqual(surveys.list_rounds(ADMIN).rounds[0].aggregateScore, 55.625)


class SurveyInputTests(unittest.TestCase):
    def test_strict_answers(self):
        for malformed in (
            {},
            {"answers": None},
            {"answers": [3] * 9},
            {"answers": [3] * 11},
            *({"answers": [3] * 9 + [value]} for value in ("3", True, 3.0, 3.5, 0, 6)),
            {"answers": [3] * 10, "email": "other@queuebrew.test"},
            {"answers": [3] * 10, "mode": "simulation"},
        ):
            with self.subTest(body=malformed), self.assertRaises(ValidationError):
                surveys.ResponseInput.model_validate(malformed)

    def test_calendar_date_format_and_order(self):
        for start, end in (
            ("2026-02-29", DAY),
            ("20261215", DAY),
            ("2026-W51-2", DAY),
            ("2026-12-15T00:00:00", DAY),
            (DAY, "2026-12-14"),
        ):
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                surveys.RoundDates(startDate=start, endDate=end)
