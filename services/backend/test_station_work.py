import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from sqlite3 import Row, connect

from cafeteria import Profile
from fastapi import HTTPException
from pydantic import ValidationError
from station_work import WorkInput, observed_utilization, record_sample, staffing_comparison


class StationWorkTest(unittest.TestCase):
    def test_bounded_observed_capacity(self):
        valid = {
            "date": "2026-11-30",
            "expectedMode": "live",
            "station": "serving",
            "start": "12:00",
            "end": "12:30",
            "staffedMinutes": 30,
            "busyMinutes": 15,
        }
        with closing(connect(":memory:")) as db:
            db.row_factory = Row
            migration = Path(__file__).parent / "migrations" / "014_station_work_samples.sql"
            db.executescript(migration.read_text(encoding="utf-8"))
            sample = WorkInput.model_validate(valid)
            record_sample(db, sample, "live", "admin@example.test")
            self.assertEqual(observed_utilization(db, "live", sample.date)[0]["utilization"], 0.5)
            self.assertEqual(observed_utilization(db, "simulation", sample.date), [])
            zero = WorkInput.model_validate(valid | {"staffedMinutes": 0, "busyMinutes": 0})
            record_sample(db, zero, "live", "admin@example.test")
            self.assertIsNone(observed_utilization(db, "live", sample.date)[0]["utilization"])
            with self.assertRaises(HTTPException):
                record_sample(db, WorkInput.model_validate(valid | {"end": "12:20"}), "live", "admin@example.test")
            for invalid in ({"busyMinutes": 31}, {"start": "13:00"}, {"staffedMinutes": 181}):
                with self.assertRaises(ValidationError):
                    WorkInput.model_validate(valid | invalid)

    def test_published_reference_and_missing_actuals(self):
        profile = Profile.model_validate_json(
            Path(__file__).with_name("cafeteria.default.json").read_text(encoding="utf-8")
        )
        planned = [{"station": "serving", "start": "12:00", "end": "12:30", "staff": 3}]
        actual = [{"station": "serving", "start": "12:00", "end": "12:30", "staff": 5}]
        rows = staffing_comparison(profile, date(2026, 11, 30), planned, actual, "15:00")
        main = next(row for row in rows if row["station"] == "serving" and row["start"] == "12:00")
        self.assertEqual((main["ie"], main["planned"], main["actual"], main["actualMinusIe"]), (4, 3, 5, 1))
        opening = rows[0]
        self.assertEqual(opening["ie"], 3)
        self.assertIsNone(opening["actual"])
