import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import database

ARRIVAL = ("2026-12-01T09:30:00.000000Z", 2, 1, "sensor", "legacy-event")
PAYMENT = ("2026-12-01T09:32:00.000000Z", 2, "live", "operator@queuebrew.test", "payment-event")
PLAN = ("2026-12-01", "live", '[{"station":"serving","start":"11:30","end":"12:00","staff":2}]')


class MigrationCompatibilityTest(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(prefix="queuebrew-schema-")))
        self.migrations = sorted(database.MIGRATIONS_PATH.glob("*.sql"))

    def initialize_through(self, version):
        directory = self.directory / f"migrations-{version}"
        directory.mkdir()
        for migration in self.migrations[:version]:
            shutil.copy2(migration, directory / migration.name)
        with patch.object(database, "MIGRATIONS_PATH", directory):
            database.initialize_database()

    def test_fresh_and_upgrade_to_018_preserve_operational_rows(self):
        for version in (0, 6, 16, 17, 18):
            with (
                self.subTest(version=version),
                patch.object(database, "DATABASE_PATH", self.directory / f"canonical-{version}.sqlite3"),
            ):
                self.initialize_through(version)
                if version:
                    with database.connection() as db:
                        db.execute(
                            "INSERT INTO users (email, role, created_at) VALUES (?, 'staff', ?)",
                            (PAYMENT[3], PAYMENT[0]),
                        )
                        db.execute(
                            """INSERT INTO payments (paid_at, party_size, mode, recorded_by, event_id, created_at)
                               VALUES (?, ?, ?, ?, ?, ?)""",
                            (*PAYMENT, PAYMENT[0]),
                        )
                        if version == 6:
                            db.execute(
                                """INSERT INTO observations (recorded_at, arrivals, departures, source, event_id, occupancy)
                                   VALUES (?, ?, ?, ?, ?, 17)""",
                                ARRIVAL,
                            )
                        else:
                            db.execute(
                                """INSERT INTO observations (recorded_at, arrivals, departures, source, event_id)
                                   VALUES (?, ?, ?, ?, ?)""",
                                ARRIVAL,
                            )
                            db.execute(
                                """INSERT INTO shift_plans (service_date, mode, plan, updated_at)
                                   VALUES (?, ?, ?, ?)""",
                                (*PLAN, PAYMENT[0]),
                            )
                database.initialize_database()
                database.initialize_database()
                with database.connection() as db:
                    versions = {row[0] for row in db.execute("SELECT version FROM schema_migrations")}
                    self.assertEqual(versions, {path.name for path in self.migrations})
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                    columns = {row["name"] for row in db.execute("PRAGMA table_info(observations)")}
                    self.assertTrue({"simulation_epoch", "captured_at", "available_at", "counter_stream_id"} <= columns)
                    self.assertNotIn("occupancy", columns)
                    if version:
                        self.assertEqual(
                            tuple(
                                db.execute(
                                    "SELECT recorded_at, arrivals, departures, source, event_id FROM observations"
                                ).fetchone()
                            ),
                            ARRIVAL,
                        )
                        self.assertEqual(
                            tuple(
                                db.execute(
                                    "SELECT paid_at, party_size, mode, recorded_by, event_id FROM payments"
                                ).fetchone()
                            ),
                            PAYMENT,
                        )
                        self.assertEqual(db.execute("SELECT role FROM users").fetchone()[0], "staff")
                    if version >= 16:
                        self.assertEqual(
                            tuple(db.execute("SELECT service_date, mode, plan FROM shift_plans").fetchone()), PLAN
                        )

    def test_reject_legacy_copy_before_removing_occupancy_or_touching_plans(self):
        source = self.directory / "legacy.sqlite3"
        backup = self.directory / "legacy-backup.sqlite3"
        with patch.object(database, "DATABASE_PATH", source):
            self.initialize_through(6)
            with database.connection() as db:
                db.executescript("""
                    CREATE TABLE shift_plans (
                      service_date TEXT, mode TEXT, plan_json TEXT, updated_at TEXT, updated_by TEXT
                    );
                    ALTER TABLE observations ADD COLUMN simulation_epoch INTEGER;
                    ALTER TABLE observations ADD COLUMN captured_at TEXT;
                    INSERT INTO schema_migrations VALUES ('007_shift_planning.sql', '2026-12-01');
                    INSERT INTO schema_migrations VALUES ('008_field_readiness.sql', '2026-12-01');
                    """)
                db.execute(
                    """INSERT INTO observations (recorded_at, arrivals, departures, source, event_id,
                       occupancy, simulation_epoch, captured_at) VALUES (?, ?, ?, ?, ?, 17, 9, ?)""",
                    (*ARRIVAL, ARRIVAL[0]),
                )
                db.execute(
                    "INSERT INTO shift_plans VALUES (?, 'live', ?, ?, 'operator@queuebrew.test')",
                    (PLAN[0], '{"soup":[],"main":[],"payment":[]}', PAYMENT[0]),
                )

        with (
            closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as legacy,
            closing(sqlite3.connect(backup)) as archive,
        ):
            legacy.backup(archive)
            self.assertEqual(list(archive.iterdump()), list(legacy.iterdump()))
            self.assertEqual(archive.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        before = backup.read_bytes()
        with (
            patch.object(database, "DATABASE_PATH", backup),
            self.assertRaisesRegex(RuntimeError, "Incompatible SQLite"),
        ):
            database.initialize_database()
        self.assertEqual(backup.read_bytes(), before)

    def test_rejects_duplicate_migration_numbers_before_opening_database(self):
        directory = self.directory / "conflicting"
        directory.mkdir()
        (directory / "007_entry_wait_model.sql").touch()
        (directory / "007_shift_planning.sql").touch()
        target = self.directory / "conflicting.sqlite3"
        with (
            patch.object(database, "DATABASE_PATH", target),
            patch.object(database, "MIGRATIONS_PATH", directory),
            self.assertRaisesRegex(RuntimeError, "Duplicate SQLite migration numbers"),
        ):
            database.initialize_database()
        self.assertFalse(target.exists())

    def test_rejects_partial_availability_migration_without_its_history_entry(self):
        target = self.directory / "partial.sqlite3"
        with patch.object(database, "DATABASE_PATH", target):
            self.initialize_through(15)
            with database.connection() as db:
                db.execute("ALTER TABLE observations ADD COLUMN captured_at TEXT")
            with self.assertRaisesRegex(RuntimeError, "Incompatible SQLite"):
                database.initialize_database()
            with database.connection() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], 15)
                self.assertNotIn(
                    "simulation_epoch", {row["name"] for row in db.execute("PRAGMA table_info(observations)")}
                )
