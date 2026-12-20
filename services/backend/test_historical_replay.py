import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import Row, connect

from historical_replay import expand_arrivals, historical_rows


class HistoricalReplayTest(unittest.TestCase):
    def test_late_arrivals_are_visible_only_after_receipt(self):
        with closing(connect(":memory:")) as db:
            db.row_factory = Row
            root = Path(__file__).with_name("migrations")
            db.execute(
                "CREATE TABLE observations (id INTEGER PRIMARY KEY, source TEXT, recorded_at TEXT, arrivals INTEGER, departures INTEGER)"
            )
            db.executescript((root / "016_observation_availability.sql").read_text())
            db.execute(
                """INSERT INTO observations (source, recorded_at, arrivals, departures, captured_at, available_at)
                   VALUES ('sensor', '2026-11-30T09:04:00.000000Z', 2, 0,
                           '2026-11-30T09:00:00.000000Z', '2026-11-30T09:04:00.000000Z')"""
            )
            db.execute(
                """INSERT INTO observations (source, recorded_at, arrivals, departures)
                   VALUES ('sensor', '2026-11-30T09:00:00.000000Z', 1, 0)"""
            )
            start = datetime(2026, 11, 30, tzinfo=UTC)
            early = start + timedelta(hours=9, minutes=1)
            later = early + timedelta(minutes=4)
            self.assertEqual(len(expand_arrivals(historical_rows(db, "live", start, early, None))), 1)
            self.assertEqual(len(expand_arrivals(historical_rows(db, "live", start, later, None))), 3)

    def test_simulated_epochs_do_not_mix_and_unknown_legacy_is_excluded(self):
        with closing(connect(":memory:")) as db:
            db.row_factory = Row
            root = Path(__file__).with_name("migrations")
            db.execute(
                "CREATE TABLE observations (id INTEGER PRIMARY KEY, source TEXT, recorded_at TEXT, arrivals INTEGER, departures INTEGER)"
            )
            db.executescript((root / "016_observation_availability.sql").read_text())
            db.executescript("""
                INSERT INTO observations (source, recorded_at, arrivals, departures, available_at, simulation_epoch)
                VALUES
                    ('simulation', '2026-11-30T09:00:00.000000Z', 7, 0, NULL, NULL),
                    ('simulation', '2026-11-30T09:00:00.000000Z', 3, 0, '2026-11-30T09:00:00.000000Z', 1),
                    ('simulation', '2026-11-30T09:00:00.000000Z', 5, 0, '2026-11-30T09:10:00.000000Z', 2);
            """)
            start = datetime(2026, 11, 30, tzinfo=UTC)
            early = start + timedelta(hours=9, minutes=1)
            late = early + timedelta(minutes=20)
            self.assertEqual(historical_rows(db, "simulation", start, early, None), [])
            self.assertEqual(len(expand_arrivals(historical_rows(db, "simulation", start, late, None))), 5)
            self.assertEqual(len(expand_arrivals(historical_rows(db, "simulation", start, late, 1))), 3)
