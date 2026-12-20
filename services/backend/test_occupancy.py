import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import clock
import database
import occupancy
from cafeteria import default_profile
from counter_coverage import record_heartbeat
from fastapi import HTTPException


class OccupancyTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DATABASE_PATH", Path(directory) / "occupancy.sqlite3"))
        database.initialize_database()
        self.profile = default_profile()
        self.now = datetime.fromisoformat("2026-12-14T14:05:00+03:00")
        self.buckets = [row for row in occupancy.service_buckets(self.profile, self.now) if row[0] == "2026-12-14"]
        self.stream = uuid4()

    def crossing(self, db, local_time, arrivals, departures, stream=None, captured=None, source="sensor"):
        moment = datetime.fromisoformat(f"2026-12-14T{local_time}+03:00")
        db.execute(
            """INSERT INTO observations (recorded_at, arrivals, departures, source, counter_stream_id, captured_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                clock.iso(moment),
                arrivals,
                departures,
                source,
                str(stream or self.stream),
                clock.iso(captured or moment),
            ),
        )

    def baseline(self, db, start="11:29:00", end="14:00:05"):
        begin = clock.iso(datetime.fromisoformat(f"2026-12-14T{start}+03:00"))
        through = clock.iso(datetime.fromisoformat(f"2026-12-14T{end}+03:00"))
        span = db.execute(
            "INSERT INTO counter_coverage (stream_id, start_at, through_at) VALUES (?, ?, ?) RETURNING id",
            (str(self.stream), begin, through),
        ).fetchone()[0]
        db.execute("INSERT INTO occupancy_baselines VALUES (?, ?, 'observer@example.test')", (begin, span))

    def test_crossings_carry_through_hours_and_peak_is_not_arrivals_or_average(self):
        with database.connection() as db:
            self.baseline(db)
            self.crossing(db, "11:40:00", 3, 0)
            self.crossing(db, "11:59:00", 0, 2)
            self.crossing(db, "12:05:00", 0, 1)
            self.crossing(db, "12:30:00", 1, 0)
            self.crossing(db, "12:45:00", 0, 1)
            self.crossing(db, "13:05:00", 20, 0, source="simulation")
            peaks = occupancy.live_peaks(db, self.buckets, clock.iso(self.now))
        self.assertEqual([peaks.get(row[2]) for row in self.buckets], [3, 1, 0, None])

    def test_reconnect_does_not_extend_a_baseline_and_negative_count_invalidates(self):
        with database.connection() as db:
            self.baseline(db, end="12:10:00")
            once = datetime.fromisoformat("2026-12-14T12:10:05+03:00")
            record_heartbeat(db, uuid4(), once)
            self.crossing(db, "11:35:00", 1, 0)
            peaks = occupancy.live_peaks(db, self.buckets, clock.iso(self.now))
            self.assertEqual([peaks.get(row[2]) for row in self.buckets], [1, None, None, None])
            self.stream = uuid4()
            self.baseline(db, start="12:50:00")
            self.crossing(db, "13:10:00", 0, 1)
            peaks = occupancy.live_peaks(db, self.buckets, clock.iso(self.now))
            self.assertNotIn(self.buckets[2][2], peaks)

    def test_delayed_crossing_in_same_coverage_span_uses_capture_hour(self):
        with database.connection() as db:
            self.baseline(db)
            self.crossing(db, "12:00:02", 4, 0, captured=datetime.fromisoformat("2026-12-14T11:59:59+03:00"))
            self.crossing(db, "12:00:03", 0, 4)
            peaks = occupancy.live_peaks(db, self.buckets, clock.iso(self.now))
            self.assertEqual(peaks[self.buckets[0][2]], 4)

    def test_unknown_stream_or_pre_baseline_capture_yields_unavailable(self):
        with database.connection() as db:
            self.baseline(db)
            self.crossing(db, "11:30:10", 4, 0, captured=datetime.fromisoformat("2026-12-14T11:28:59+03:00"))
            self.assertEqual(occupancy.live_peaks(db, self.buckets, clock.iso(self.now)), {})
            db.execute("DELETE FROM observations")
            self.crossing(db, "11:30:10", 4, 0, stream=uuid4())
            self.assertEqual(occupancy.live_peaks(db, self.buckets, clock.iso(self.now)), {})

    def test_confirm_empty_requires_recent_heartbeat_and_live_mode(self):
        payload = occupancy.EmptyRoomConfirmation(empty=True)
        admin = {"email": "observer@example.test"}
        with (
            patch("occupancy.datamode.is_simulation", return_value=False),
            patch("occupancy.clock.real_now", return_value=self.now),
        ):
            with self.assertRaises(HTTPException) as unavailable:
                occupancy.confirm_empty(payload, admin)
            self.assertEqual(unavailable.exception.status_code, 409)
            with database.connection() as db:
                record_heartbeat(db, self.stream, self.now - timedelta(seconds=2))
            self.assertEqual(occupancy.confirm_empty(payload, admin), {"confirmedAt": clock.iso(self.now)})
        with patch("occupancy.datamode.is_simulation", return_value=True), self.assertRaises(HTTPException):
            occupancy.confirm_empty(payload, admin)

    def test_simulation_keeps_one_epoch_per_local_day(self):
        with database.connection() as db:
            rows = [
                (1, *self.buckets[0][2:], 99),
                (2, *self.buckets[1][2:], 4),
                (2, *self.buckets[2][2:], 0),
            ]
            db.executemany("INSERT INTO simulation_occupancy_hours VALUES (?, ?, ?, ?)", rows)
            peaks = occupancy.simulation_peaks(db, self.buckets, self.now, 2, self.profile)
            self.assertEqual([peaks.get(row[2]) for row in self.buckets], [None, 4, 0, None])
            tomorrow = self.now + timedelta(days=1)
            self.assertEqual(occupancy.simulation_peaks(db, self.buckets, tomorrow, 3, self.profile), peaks)
            db.execute(
                """INSERT INTO observations (recorded_at, arrivals, departures, source, simulation_epoch)
                   VALUES (?, 1, 0, 'simulation', 3)""",
                (self.buckets[0][2],),
            )
            self.assertEqual(occupancy.simulation_peaks(db, self.buckets, tomorrow, 4, self.profile), {})

    def test_skipped_local_hour_is_not_a_covered_window(self):
        profile = self.profile.model_copy(
            update={"timezone": "Europe/Paris", "openTime": "01:00", "closeTime": "04:00"}
        )
        now = datetime.fromisoformat("2026-03-29T04:05:00+02:00")
        buckets = [row for row in occupancy.service_buckets(profile, now) if row[0] == "2026-03-29"]
        self.assertEqual([row[1] for row in buckets], [1, 3])

    def test_forward_upgrade_preserves_legacy_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            old = Path(directory) / "migrations"
            old.mkdir()
            for migration in sorted(database.MIGRATIONS_PATH.glob("*.sql"))[:16]:
                shutil.copy2(migration, old / migration.name)
            with patch.object(database, "DATABASE_PATH", Path(directory) / "upgrade.sqlite3"):
                with patch.object(database, "MIGRATIONS_PATH", old):
                    database.initialize_database()
                with database.connection() as db:
                    self.crossing_before_upgrade(db)
                database.initialize_database()
                database.initialize_database()
                with database.connection() as db:
                    row = db.execute("SELECT arrivals, counter_stream_id FROM observations").fetchone()
                    self.assertEqual(tuple(row), (3, None))
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], 18)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def crossing_before_upgrade(self, db):
        db.execute(
            """INSERT INTO observations (recorded_at, arrivals, departures, source) VALUES (?, 3, 1, 'sensor')""",
            (clock.iso(self.now),),
        )
