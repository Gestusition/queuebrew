from datetime import datetime, timedelta
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import cafeteria
import clock
import database
import datamode
import stopwatch
from fastapi import HTTPException
from pydantic import ValidationError


def at(time):
    return datetime.fromisoformat(f"2025-01-13T{time}+03:00")


class StopwatchTests(TestCase):
    def test_offsets_and_strict_timestamp_inputs(self):
        for invalid in (1, "2025-01-13T12:00:00", "bad-time"):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                stopwatch.StopwatchInput(entryAt=invalid, paymentAt="2025-01-13T12:05:00+03:00")

    def test_half_hours_and_error_and_signed_bias(self):
        profile = cafeteria.default_profile()
        adjustments = timedelta(seconds=sum(profile.service_seconds()) + profile.walkSeconds)
        entries = [at("12:00:00"), at("12:10:00"), at("12:30:00")]
        pairs = [
            (entry, entry + timedelta(minutes=wait) + adjustments)
            for entry, wait in zip(entries, (4, 6, 2), strict=True)
        ]
        with patch.object(stopwatch.wait_model, "estimates_for_entries", return_value=[3, 8, 2]) as replay:
            first, second = stopwatch.compare_samples(pairs, entries, profile, {})
        replay.assert_called_once()
        self.assertEqual(first["start"], "12:00")
        self.assertEqual(first["pairCount"], 2)
        self.assertEqual(first["comparedCount"], 2)
        self.assertEqual(first["adjustedQueueMinutes"], 5)
        self.assertEqual(first["maeMinutes"], 1.5)
        self.assertEqual(first["biasMinutes"], 0.5)
        self.assertEqual(second["start"], "12:30")
        self.assertEqual(second["maeMinutes"], 0)

    def test_unmatched_probe_and_empty_history(self):
        profile = cafeteria.default_profile()
        entry = at("12:10:00")
        pairs = [(entry, entry + timedelta(minutes=5))]
        [empty] = stopwatch.compare_samples(pairs, [], profile, {})
        self.assertEqual(empty["elapsedMinutes"], 5)
        self.assertEqual(empty["comparedCount"], 0)
        self.assertIsNone(empty["predictedQueueMinutes"])
        earlier = at("12:00:00")
        later = at("12:15:00")
        with patch.object(stopwatch.wait_model, "estimates_for_entries", return_value=[0, 2]) as replay:
            [result] = stopwatch.compare_samples(pairs, [earlier, later], profile, {})
        self.assertEqual(replay.call_args.args[0], [720, 730])
        self.assertEqual(result["predictedQueueMinutes"], 2)

    def test_upgrade_persistence_after_closing_and_mode(self):
        with TemporaryDirectory(prefix="queuebrew-stopwatch-") as directory:
            root = Path(directory)
            old = root / "migrations"
            old.mkdir()
            for path in database.MIGRATIONS_PATH.glob("0[01][0-9]_*.sql"):
                if path.name < "013":
                    copy2(path, old)
            with (
                patch.object(database, "DATABASE_PATH", root / "test.sqlite3"),
                patch.object(clock, "real_now", return_value=at("23:00:00")),
            ):
                with patch.object(database, "MIGRATIONS_PATH", old):
                    database.initialize_database()
                admin = {"email": "synthetic-stopwatch@queuebrew.test"}
                with database.connection() as db:
                    db.execute(
                        "INSERT INTO users (email, role, created_at) VALUES (?, 'admin', ?)",
                        (admin["email"], clock.iso(at("12:00:00"))),
                    )
                database.initialize_database()
                payload = stopwatch.StopwatchInput(
                    entryAt=at("14:59:00").isoformat(), paymentAt=at("15:04:00").isoformat()
                )
                with patch.object(datamode, "is_simulation", return_value=False):
                    self.assertEqual(stopwatch.record_stopwatch_pair(payload, admin)["date"], at("12:00:00").date())
                    with self.assertRaises(HTTPException) as order:
                        stopwatch.record_stopwatch_pair(
                            stopwatch.StopwatchInput(
                                entryAt=payload.paymentAt.isoformat(), paymentAt=payload.entryAt.isoformat()
                            ),
                            admin,
                        )
                    self.assertEqual(order.exception.status_code, 400)
                    database.initialize_database()
                    result = stopwatch.get_stopwatch_summary(at("12:00:00").date(), admin)
                    self.assertEqual(result["halfHours"][0]["elapsedMinutes"], 5)
                with patch.object(datamode, "is_simulation", return_value=True):
                    self.assertEqual(stopwatch.get_stopwatch_summary(at("12:00:00").date(), admin)["halfHours"], [])
                    with self.assertRaises(HTTPException) as refused:
                        stopwatch.record_stopwatch_pair(payload, admin)
                    self.assertEqual(refused.exception.status_code, 409)
