import unittest
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from sqlite3 import Row, connect
from uuid import uuid4

from arrival_kpis import forecast_windows, observed_service
from cafeteria import Profile
from counter_coverage import covers, record_heartbeat

DAY = date(2026, 11, 30)


class CoverageTest(unittest.TestCase):
    def test_span_breaks_on_gap_and_reconnect(self):
        with closing(connect(":memory:")) as db:
            db.row_factory = Row
            db.executescript(Path(__file__).with_name("migrations").joinpath("015_counter_coverage.sql").read_text())
            start = datetime(2026, 11, 30, 9, tzinfo=UTC)
            stream = uuid4()
            record_heartbeat(db, stream, start)
            self.assertFalse(covers(db, start, start + timedelta(seconds=1)))
            record_heartbeat(db, stream, start + timedelta(seconds=3))
            self.assertTrue(covers(db, start, start + timedelta(seconds=3)))
            record_heartbeat(db, uuid4(), start + timedelta(seconds=5))
            record_heartbeat(db, stream, start + timedelta(seconds=20))
            self.assertFalse(covers(db, start, start + timedelta(seconds=20)))

    def test_matched_zero_missing_and_stopwatch_threshold(self):
        profile = Profile.model_validate_json(Path(__file__).with_name("cafeteria.default.json").read_text())
        with closing(connect(":memory:")) as db:
            db.row_factory = Row
            db.executescript("""
                CREATE TABLE observations (source TEXT, recorded_at TEXT, arrivals INTEGER, captured_at TEXT, available_at TEXT);
                CREATE TABLE stopwatch_pairs (entry_at TEXT, payment_at TEXT);
                CREATE TABLE counter_coverage (start_at TEXT, through_at TEXT);
                INSERT INTO counter_coverage VALUES
                    ('2026-11-30T08:30:00.000000Z', '2026-11-30T09:00:00.000000Z');
                INSERT INTO observations (source, recorded_at, arrivals) VALUES ('simulation', '2026-11-30T08:32:00.000000Z', 12);
                INSERT INTO stopwatch_pairs VALUES
                    ('2026-11-30T08:31:00.000000Z', '2026-11-30T08:35:00.000000Z'),
                    ('2026-11-30T08:32:00.000000Z', '2026-11-30T08:42:00.000000Z');
            """)
            now = datetime(2026, 11, 30, 9, 5, tzinfo=UTC)
            live = forecast_windows(db, profile, DAY, now, "live")
            self.assertEqual((live[0]["forecastToDate"], live[0]["recordedArrivals"], live[0]["error"]), (100, 0, -100))
            self.assertIsNone(live[1]["recordedArrivals"])
            simulated = forecast_windows(db, profile, DAY, now, "simulation")
            self.assertEqual(simulated[0]["recordedArrivals"], 12)
            self.assertIsNone(simulated[0]["error"])
            self.assertEqual(observed_service(db, profile, DAY, "live"), {"samples": 2, "shareWithinTarget": 0.5})
            self.assertIsNone(observed_service(db, profile, DAY, "simulation")["shareWithinTarget"])
