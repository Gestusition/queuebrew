import csv
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

import clock
import database
import historical_replay
import shift_comparison
import staffing
from cafeteria import default_profile
from pydantic import ValidationError

DAY = date(2026, 10, 5)
ADMIN = {"email": "comparison@queuebrew.test", "role": "admin"}
ADDED_STAFF = [
    {"station": "serving", "start": "11:45", "end": "12:15", "staff": 4},
    {"station": "payment", "start": "13:00", "end": "13:30", "staff": 2},
]


def comparison(*plans, day=DAY):
    return shift_comparison.ComparisonInput(
        date=day, plans=[{"label": f"Plan {index}", "rows": rows} for index, rows in enumerate(plans, 1)]
    )


class PlanComparisonInputTests(TestCase):
    def test_one_and_three_are_accepted_and_zero_or_four_are_rejected(self):
        self.assertEqual(len(comparison([]).plans), 1)
        self.assertEqual(len(comparison([], [], []).plans), 3)
        for plans in ((), ([], [], [], [])):
            with self.subTest(plans=plans), self.assertRaises(ValidationError):
                comparison(*plans)

    def test_station_count_time_and_overlaps_use_shift_validation(self):
        first = ADDED_STAFF[0]
        invalid = [
            [{**first, "station": "unknown"}],
            [{**first, "staff": True}],
            [{**first, "staff": 7}],
            [{**first, "start": "25:00"}],
            [{**first, "end": "11:00"}],
            [first, {**first, "start": "12:00", "end": "12:30"}],
        ]
        for rows in invalid:
            with self.subTest(rows=rows), self.assertRaises(ValidationError):
                comparison(rows)
        rows = [first, {**first, "start": "12:15", "end": "12:30"}, {**first, "station": "payment"}]
        self.assertEqual(len(comparison(rows).plans[0].rows), 3)


class PlanComparisonTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory(prefix="queuebrew-comparison-"))
        self.enterContext(patch.object(database, "DATABASE_PATH", Path(folder) / "queuebrew.sqlite3"))
        self.profile = default_profile()
        self.enterContext(patch.object(shift_comparison, "get_profile", return_value=self.profile))
        self.enterContext(patch.object(historical_replay, "get_profile", return_value=self.profile))
        self.mode = self.enterContext(patch.object(shift_comparison.datamode, "current_mode", return_value="live"))
        self.enterContext(
            patch.object(
                historical_replay, "replay_clock", return_value=(datetime.fromisoformat("2026-10-06T14:00:00+03:00"), 3)
            )
        )
        database.initialize_database()

    def add_entries(self, rows):
        zone = ZoneInfo(self.profile.timezone)
        entries = []
        for at, count, source in rows:
            recorded = clock.iso(datetime.fromisoformat(at).replace(tzinfo=zone))
            entries.append((recorded, count, source, recorded, 2 if source == "simulation" else None))
        with database.connection() as db:
            db.executemany(
                """INSERT INTO observations(recorded_at, arrivals, departures, source, available_at, simulation_epoch)
                   VALUES (?, ?, 0, ?, ?, ?)""",
                entries,
            )

    def test_shared_cohort_percentile_strict_alert_and_staff_minutes(self):
        self.add_entries(
            [
                (f"{DAY}T11:20:00", 1, "sensor"),
                (f"{DAY}T11:30:00", 2, "sensor"),
                (f"{DAY}T12:29:00", 1, "sensor"),
                (f"{DAY}T12:30:00", 1, "sensor"),
                (f"{DAY}T15:00:00", 1, "sensor"),
                (f"{DAY}T11:33:00", 7, "simulation"),
                ("2026-10-06T11:30:00", 9, "sensor"),
            ]
        )
        with patch.object(
            shift_comparison.wait_model, "estimates_for_entries", return_value=[0, 3, 10, 15, 5]
        ) as replay:
            result = shift_comparison.compare_shift_plans(comparison([], ADDED_STAFF, ADDED_STAFF), ADMIN)
        self.assertEqual(replay.call_count, 3)
        self.assertTrue(all(call.args[0] == [680, 690, 690, 749, 750] for call in replay.call_args_list))
        plain, extra, identical = result["plans"]
        self.assertEqual(extra["halfHours"], identical["halfHours"])
        first, second, third, empty = extra["halfHours"][:4]
        self.assertEqual(
            first,
            {
                "start": "11:30",
                "end": "12:00",
                "recordedEntries": 2,
                "estimatedEntries": 2,
                "meanWaitMinutes": 6.5,
                "p90WaitMinutes": 9.3,
                "shareOverAlert": 0.0,
                "extraStaffMinutes": 30,
            },
        )
        self.assertEqual(plain["halfHours"][0]["extraStaffMinutes"], 0)
        self.assertEqual(second["extraStaffMinutes"], 30)
        self.assertEqual(second["shareOverAlert"], 1.0)
        self.assertEqual(third["meanWaitMinutes"], 5)
        self.assertEqual(empty["extraStaffMinutes"], 30)
        self.assertIsNone(empty["meanWaitMinutes"])
        self.assertIsNone(empty["p90WaitMinutes"])
        self.assertIsNone(empty["shareOverAlert"])

    def test_mode_and_database_contents_are_preserved(self):
        saved = [{"station": "payment", "start": "12:00", "end": "12:30", "staff": 2}]
        staffing.store_plan("live", DAY, saved, "manual", ADMIN["email"])
        self.add_entries([(f"{DAY}T11:45:00", 1, "sensor"), (f"{DAY}T11:45:00", 4, "simulation")])
        with database.connection() as db:
            before = list(db.iterdump())
        with patch.object(staffing, "resolved_plan") as resolve:
            live = shift_comparison.compare_shift_plans(comparison(ADDED_STAFF), ADMIN)
            self.mode.return_value = "simulation"
            simulated = shift_comparison.compare_shift_plans(comparison(ADDED_STAFF), ADMIN)
        resolve.assert_not_called()
        self.assertEqual(live["mode"], "live")
        self.assertEqual(live["plans"][0]["halfHours"][0]["recordedEntries"], 1)
        self.assertEqual(simulated["mode"], "simulation")
        self.assertEqual(simulated["plans"][0]["halfHours"][0]["recordedEntries"], 4)
        with database.connection() as db:
            self.assertEqual(list(db.iterdump()), before)

    def test_full_day_replay_and_export_use_only_the_same_simulation_epoch(self):
        self.mode.return_value = "simulation"
        recorded = clock.iso(datetime.fromisoformat(f"{DAY}T11:45:00+03:00"))
        with database.connection() as db:
            db.executemany(
                """INSERT INTO observations(recorded_at, arrivals, departures, source, available_at, simulation_epoch)
                   VALUES (?, ?, 0, 'simulation', ?, ?)""",
                [(recorded, 3, recorded, 1), (recorded, 5, recorded, 2)],
            )
            before = list(db.iterdump())

        result = shift_comparison.compare_shift_plans(comparison([], ADDED_STAFF), ADMIN)
        export = historical_replay.arrival_export(DAY, None, ADMIN)
        exported = sum(int(row["arrival_count"]) for row in csv.DictReader(StringIO(export.body.decode())))
        self.assertEqual(exported, 5)
        for plan in result["plans"]:
            self.assertEqual(sum(row["recordedEntries"] for row in plan["halfHours"]), exported)
        self.assertEqual(result["replayThrough"], export.headers["x-queuebrew-replay-through"])
        with database.connection() as db:
            self.assertEqual(list(db.iterdump()), before)

    def test_live_replay_and_export_use_capture_time_only_after_receipt(self):
        captured = clock.iso(datetime.fromisoformat(f"{DAY}T11:59:00+03:00"))
        received = clock.iso(datetime.fromisoformat(f"{DAY}T12:04:00+03:00"))
        with database.connection() as db:
            db.execute(
                """INSERT INTO observations(recorded_at, arrivals, departures, source, captured_at, available_at)
                   VALUES (?, 4, 0, 'sensor', ?, ?)""",
                (received, captured, received),
            )
        for cutoff, expected in [(None, 4), ("12:00", 0), ("12:05", 4)]:
            with self.subTest(cutoff=cutoff):
                result = shift_comparison.compare_shift_plans(comparison([]).model_copy(update={"asOf": cutoff}), ADMIN)
                export = historical_replay.arrival_export(DAY, cutoff, ADMIN)
                rows = list(csv.DictReader(StringIO(export.body.decode())))
                self.assertEqual(sum(int(row["arrival_count"]) for row in rows), expected)
                if rows:
                    self.assertEqual(rows[0]["entry_time"], captured)
                self.assertEqual(result["plans"][0]["halfHours"][0]["recordedEntries"], expected)
                self.assertEqual(result["replayThrough"], export.headers["x-queuebrew-replay-through"])

    def test_missing_model_retains_recorded_entry_count_and_cost(self):
        self.add_entries([(f"{DAY}T11:45:00", 3, "sensor")])
        error = shift_comparison.wait_model.ModelLoadError("Missing model")
        with patch.object(shift_comparison.wait_model, "estimates_for_entries", side_effect=error):
            result = shift_comparison.compare_shift_plans(comparison(ADDED_STAFF), ADMIN)
        first = result["plans"][0]["halfHours"][0]
        self.assertEqual(first["recordedEntries"], 3)
        self.assertEqual(first["estimatedEntries"], 0)
        self.assertIsNone(first["meanWaitMinutes"])
        self.assertEqual(first["extraStaffMinutes"], 30)
