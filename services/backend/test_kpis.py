import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import cafeteria
import clock
import database
import datamode
import kpis
import model
import staffing
import wait_model
from metrics import extra_staff_minutes, wait_metrics

NOW = datetime.fromisoformat("2026-12-14T12:00:00+03:00")
DAY = NOW.date()


def instant(day, time):
    return datetime.fromisoformat(f"{day}T{time}:00+03:00")


class DailyKpiTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix="queuebrew-kpi-"))
        self.enterContext(patch.object(database, "DATABASE_PATH", Path(directory) / "test.sqlite3"))
        self.enterContext(patch.object(datamode, "_mode", "live"))
        self.enterContext(patch.object(clock, "now", return_value=NOW))
        self.enterContext(patch.dict(model._day_cache, clear=True))
        self.enterContext(patch.dict(model._totals_cache, clear=True))
        profile = cafeteria.default_profile()
        self.enterContext(patch.object(kpis, "get_profile", return_value=profile))
        self.enterContext(patch.object(model, "get_profile", return_value=profile))
        self.enterContext(patch.object(staffing, "get_profile", return_value=profile))
        database.initialize_database()

    def arrivals(self, time, count, source="sensor", day=DAY):
        with database.connection() as db:
            db.execute(
                "INSERT INTO observations (recorded_at, arrivals, departures, source) VALUES (?, ?, 0, ?)",
                (clock.iso(instant(day, time)), count, source),
            )

    def snapshot(self):
        with database.connection() as db:
            return list(db.iterdump())

    def test_daily_cohort_contrast_and_effective_staffing_are_read_only(self):
        self.arrivals("11:25", 1)
        self.arrivals("11:40", 2)
        self.arrivals("11:45", 1)
        self.arrivals("12:30", 50)
        self.arrivals("11:42", 4, source="simulation")
        rows = [
            {"station": "serving", "start": "11:40", "end": "12:10", "staff": 4},
            {"station": "payment", "start": "11:30", "end": "11:45", "staff": 2},
        ]
        register = {
            "byDay": {DAY.isoformat(): {"count": 2, "calibratedMaeMinutes": 1.25, "calibratedBiasMinutes": -0.25}}
        }
        before = self.snapshot()
        with (
            patch.object(staffing, "resolved_plan", return_value=(rows, "actual")) as resolved,
            patch.object(model, "field_check", return_value=register) as check,
            patch.object(wait_model, "estimates_for_entries", return_value=[50, 10, 13, 7]) as estimate,
        ):
            report = kpis.get_kpis(days=1)

        self.assertEqual(report["mode"], "live")
        self.assertEqual(report["waitAlertMinutes"], 10)
        self.assertEqual(
            report["days"],
            [
                {
                    "date": DAY,
                    "recordedEntries": 4,
                    "eligibleEntries": 3,
                    "estimatedEntries": 3,
                    "meanWaitMinutes": 10,
                    "highestWaitMinutes": 13,
                    "shareOverAlert": 1 / 3,
                    "modeledWithinServiceTarget": 0,
                    "matchedPayments": 2,
                    "registerMaeMinutes": 1.25,
                    "registerBiasMinutes": -0.25,
                    "extraStaffMinutes": 55,
                    "staffingSource": "actual",
                    "partialDay": True,
                }
            ],
        )
        resolved.assert_called_once_with("live", DAY, generate=False)
        check.assert_called_once_with(include_days=True, mode="live", now=NOW)
        self.assertEqual(estimate.call_args.args[0], [685, 700, 700, 705])
        self.assertEqual(self.snapshot(), before)

    def test_simulation_uses_saved_mode_plan_and_no_ineligible_estimates(self):
        self.arrivals("11:40", 2)
        self.arrivals("08:00", 5, source="simulation")
        rows = [{"station": "serving", "start": "11:55", "end": "12:15", "staff": 4}]
        staffing.store_plan("simulation", DAY, rows, "manual", None)
        staffing.store_plan(
            "live", DAY, [{"station": "serving", "start": "11:30", "end": "15:00", "staff": 5}], "manual", None
        )
        before = self.snapshot()

        with patch.object(datamode, "_mode", "simulation"):
            report = kpis.get_kpis(days=1)
        day = report["days"][0]
        self.assertEqual(report["mode"], "simulation")
        self.assertEqual(day["recordedEntries"], 5)
        self.assertEqual(day["eligibleEntries"], 0)
        self.assertEqual(day["estimatedEntries"], 0)
        for key in (
            "meanWaitMinutes",
            "highestWaitMinutes",
            "shareOverAlert",
            "registerMaeMinutes",
            "registerBiasMinutes",
        ):
            self.assertIsNone(day[key], key)
        self.assertEqual(day["staffingSource"], "manual")
        self.assertEqual(day["extraStaffMinutes"], 10)
        self.assertEqual(self.snapshot(), before)

    def test_model_failure_retains_recorded_coverage(self):
        self.arrivals("11:40", 3)
        with patch.object(
            wait_model, "estimates_for_entries", side_effect=wait_model.ModelLoadError("model unavailable")
        ):
            day = kpis.get_kpis(days=1)["days"][0]
        self.assertEqual(day["recordedEntries"], 3)
        self.assertEqual(day["eligibleEntries"], 3)
        self.assertEqual(day["estimatedEntries"], 0)
        self.assertIsNone(day["meanWaitMinutes"])
        self.assertEqual(day["staffingSource"], "usual")
        self.assertEqual(day["extraStaffMinutes"], 0)

    def test_register_daily_breakdown_preserves_the_existing_summary(self):
        self.arrivals("11:40", 2)
        paid = clock.iso(instant(DAY, "11:44"))
        with database.connection() as db:
            db.execute(
                "INSERT INTO payments (paid_at, party_size, mode, created_at) VALUES (?, 2, 'live', ?)",
                (paid, paid),
            )
        with patch.object(model, "day_estimates", return_value=([1, 2], [1.5, 2.5])):
            current = model.field_check()
            daily = model.field_check(include_days=True)
        self.assertNotIn("byDay", current)
        self.assertEqual(current["overall"]["count"], 2)
        self.assertEqual(daily.pop("byDay"), {DAY.isoformat(): current["overall"]})
        self.assertEqual(daily, current)

    def test_empty_cohort_and_interval_cost(self):
        self.assertEqual(kpis.get_kpis(days=1)["days"], [])
        self.assertIsNone(wait_metrics([], 10)["meanWaitMinutes"])
        rows = [
            {"station": "serving", "start": "11:30", "end": "12:00", "staff": 1},
            {"station": "payment", "start": "11:45", "end": "12:15", "staff": 3},
        ]
        self.assertEqual(extra_staff_minutes(rows, {"serving": 2, "payment": 1}, 710, 720), 20)


if __name__ == "__main__":
    unittest.main()
