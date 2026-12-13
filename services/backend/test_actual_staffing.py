import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from threading import Barrier, local
from unittest.mock import patch

import cafeteria
import clock
import database
import datamode
import model
import payments
import shifts
import simulation
import staffing
from fastapi import HTTPException
from pydantic import ValidationError

DAY = date(2026, 12, 15)
ADMIN = {"email": "manager@queuebrew.test"}


def row(station: str, start: str, end: str, staff: int) -> dict:
    return {"station": station, "start": start, "end": end, "staff": staff}


class ActualStaffingTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(database, "DATABASE_PATH", self.directory / "staffing.sqlite3"))
        self.enterContext(patch.object(cafeteria, "_cached", None))
        self.enterContext(patch.object(staffing, "_suggestions", {}))
        self.enterContext(patch.object(staffing, "_needs", {}))
        self.enterContext(patch.object(model, "_day_cache", {}))
        self.enterContext(patch.object(model, "_totals_cache", {}))
        self.clock = self.enterContext(patch.object(clock, "now"))
        self.mode = self.enterContext(patch.object(datamode, "current_mode", return_value="live"))
        self.set_clock("11:45")
        database.initialize_database()

    def set_clock(self, time: str, day: date = DAY):
        self.clock.return_value = datetime.fromisoformat(f"{day.isoformat()}T{time}+03:00")

    def record(self, serving: int, payment: int, mode=None):
        return shifts.record_actual_staffing(
            shifts.ActualNowInput(serving=serving, payment=payment, expectedMode=mode), ADMIN
        )

    def confirm(self, day: date = DAY, mode=None):
        return shifts.confirm_actual_staffing(shifts.ConfirmActualInput(date=day, expectedMode=mode), ADMIN)

    def test_upgrade_preserves_existing_plans_without_fabricating_actual_records(self):
        old_migrations = self.directory / "old_migrations"
        old_migrations.mkdir()
        for migration in database.MIGRATIONS_PATH.glob("[0-9][0-9][0-9]_*.sql"):
            if migration.name[:3] <= "010":
                copyfile(migration, old_migrations / migration.name)
        plan = [row("serving", "12:00", "13:00", 3)]
        with patch.object(database, "DATABASE_PATH", self.directory / "upgrade.sqlite3"):
            with patch.object(database, "MIGRATIONS_PATH", old_migrations):
                database.initialize_database()
                staffing.store_plan("live", DAY, plan, "manual", ADMIN["email"])
            database.initialize_database()
            self.assertEqual(staffing.resolved_plan("live", DAY), (plan, "manual"))
            self.assertIsNone(shifts.shift_plan_payload("live", DAY)["actual"])
            self.record(4, 2)
            database.initialize_database()
            self.assertEqual(shifts.shift_plan_payload("live", DAY)["rows"], plan)
            self.assertEqual(staffing.resolved_plan("live", DAY)[1], "actual")

    def test_resolver_prioritizes_actual_then_manual_auto_and_usual(self):
        self.assertEqual(staffing.resolved_plan("live", DAY), ([], "usual"))
        auto = [row("serving", "11:30", "13:00", 3)]
        with patch.object(staffing, "cached_suggestion", return_value={"measured": True, "rows": auto}):
            self.assertEqual(staffing.resolved_plan("live", DAY), (auto, "auto"))
            planned_rows = [row("serving", "11:30", "13:00", 5)]
            manual = shifts.ShiftPlanInput(date=DAY, rows=planned_rows)
            self.assertEqual(shifts.save_shift_plan(manual, ADMIN)["effectiveSource"], "manual")
            result = self.record(4, 2)
            self.assertEqual(result["rows"], planned_rows)
            self.assertEqual(result["source"], "manual")
            self.assertEqual(result["effectiveSource"], "actual")
            self.assertEqual(result["effectiveFrom"], "11:45")
            actual_rows = [row("serving", "11:45", "15:00", 4), row("payment", "11:45", "15:00", 2)]
            self.assertEqual(result["actual"]["rows"], actual_rows)
            self.assertEqual(staffing.planned_schedule("live", DAY), (planned_rows, "manual"))
            fitted, source = staffing.resolved_plan("live", DAY, generate=False)
            self.assertEqual(source, "actual")
            self.assertEqual(fitted, [row("serving", "11:30", "11:45", 5), *actual_rows])
            self.assertIsNone(result["actual"]["confirmedAt"])
            updated = shifts.save_shift_plan(shifts.ShiftPlanInput(date=DAY, rows=[]), ADMIN)
            self.assertEqual(updated["actual"]["rows"], actual_rows)
            self.assertEqual(staffing.resolved_plan("live", DAY), (actual_rows, "actual"))
            updated = shifts.use_automatic_plan(shifts.AutoPlanInput(date=DAY), ADMIN)
            self.assertEqual(updated["rows"], auto)
            self.assertEqual(updated["actual"]["rows"], actual_rows)
            self.assertEqual(
                staffing.resolved_plan("live", DAY),
                ([row("serving", "11:30", "11:45", 3), *actual_rows], "actual"),
            )

    def test_intraday_changes_keep_earlier_counts_and_resume_plan_after_close(self):
        planned = [row("serving", "11:00", "16:00", 5), row("payment", "11:30", "13:15", 3)]
        staffing.store_plan("live", DAY, planned, "manual", ADMIN["email"])
        self.record(4, 1)
        self.set_clock("12:21:03")
        changes = self.record(2, 2)["actual"]["rows"]
        self.assertEqual(
            changes,
            [
                row("serving", "11:45", "12:21", 4),
                row("serving", "12:21", "15:00", 2),
                row("payment", "11:45", "12:21", 1),
                row("payment", "12:21", "15:00", 2),
            ],
        )
        fitted, _ = staffing.resolved_plan("live", DAY)
        usual = cafeteria.get_profile().usual_staff()
        for minute, expected in (
            (11 * 60 + 44.99, {"serving": 5, "payment": 3}),
            (11 * 60 + 45, {"serving": 4, "payment": 1}),
            (12 * 60 + 21, {"serving": 2, "payment": 2}),
            (15 * 60, {"serving": 5, "payment": usual["payment"]}),
            (16 * 60, usual),
        ):
            with self.subTest(minute=minute):
                self.assertEqual(shifts.staff_now(fitted, usual, minute), expected)

    def test_concurrent_changes_are_ordered_by_observation_time_and_kept(self):
        barrier = Barrier(2, timeout=5)
        thread = local()
        late = datetime.fromisoformat(f"{DAY.isoformat()}T12:12:50+03:00")
        early = datetime.fromisoformat(f"{DAY.isoformat()}T12:12:01+03:00")

        def record(moment, count):
            thread.moment = moment
            barrier.wait()
            return self.record(count, 1)

        with (
            patch.object(clock, "now", side_effect=lambda **_: thread.moment),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            late_request = pool.submit(record, late, 6)
            early_request = pool.submit(record, early, 3)
            self.assertEqual(late_request.result()["effectiveFrom"], "12:12")
            self.assertEqual(early_request.result()["effectiveFrom"], "12:12")
        with database.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM actual_shift_changes").fetchone()[0], 2)
        self.assertEqual(staffing.resolved_plan("live", DAY)[0][0], row("serving", "12:12", "15:00", 6))

    def test_opening_closing_confirmation_midnight_and_mode(self):
        self.set_clock("11:29:59")
        with self.assertRaises(HTTPException) as before:
            self.record(3, 2)
        self.assertEqual(before.exception.status_code, 409)
        self.set_clock("11:30")
        self.record(3, 2)
        self.set_clock("15:00")
        with self.assertRaises(HTTPException) as closed:
            self.record(3, 2)
        self.assertEqual(closed.exception.status_code, 409)
        with self.assertRaises(HTTPException) as same_day:
            self.confirm()
        self.assertEqual(same_day.exception.status_code, 409)
        self.set_clock("00:00", DAY + timedelta(days=1))
        self.mode.return_value = "simulation"
        self.assertIsNone(shifts.shift_plan_payload("simulation", DAY)["actual"])
        with self.assertRaises(HTTPException) as cross_mode:
            self.confirm(mode="live")
        self.assertEqual(cross_mode.exception.status_code, 409)
        with self.assertRaises(HTTPException) as absent:
            self.confirm()
        self.assertEqual(absent.exception.status_code, 404)
        self.mode.return_value = "live"
        confirmed = self.confirm()["actual"]
        self.assertIsNotNone(confirmed["confirmedAt"])
        self.assertEqual(confirmed["confirmedBy"], ADMIN["email"])
        self.assertEqual(self.confirm()["actual"], confirmed)
        self.set_clock("11:45")
        with self.assertRaises(HTTPException) as already_confirmed:
            self.record(5, 1)
        self.assertEqual(already_confirmed.exception.status_code, 409)

    def test_simulation_circuit_receives_actual_staffing_in_its_own_mode(self):
        self.mode.return_value = "simulation"
        self.record(4, 2, "simulation")
        self.mode.return_value = "live"
        self.record(2, 1, "live")
        with (
            patch.object(simulation, "_state_locked", return_value={}),
            patch.object(
                simulation, "status_payload", return_value={"localClock": self.clock.return_value.isoformat()}
            ),
        ):
            rows = simulation.circuit_clock()["shiftPlan"]
        self.assertEqual(rows, [row("serving", "11:45", "15:00", 4), row("payment", "11:45", "15:00", 2)])
        self.assertEqual(staffing.resolved_plan("live", DAY)[0][0]["staff"], 2)

    def test_register_summary_and_model_use_actual_staffing(self):
        self.record(5, 2)
        self.assertEqual(model.current_estimate()["staffSource"], "actual")
        self.assertEqual(payments.payments_today(ADMIN)["plan"]["now"], {"serving": 5, "payment": 2})
        self.set_clock("11:49")
        at_entry = clock.iso(self.clock.return_value)
        self.set_clock("11:51")
        at_payment = clock.iso(self.clock.return_value)
        with database.connection() as db:
            db.execute(
                "INSERT INTO observations (recorded_at, arrivals, departures, source) VALUES (?, 1, 0, 'sensor')",
                (at_entry,),
            )
            db.execute(
                "INSERT INTO payments (paid_at, party_size, mode, created_at) VALUES (?, 1, 'live', ?)",
                (at_payment, at_payment),
            )
        with patch.object(model, "day_estimates", wraps=model.day_estimates) as replay:
            self.assertEqual(model.field_check()["overall"]["count"], 1)
        expected = model.wait_model.schedule(
            staffing.resolved_plan("live", DAY)[0],
            cafeteria.get_profile().usual_staff(),
            cafeteria.get_profile().service_seconds(),
        )
        self.assertEqual(replay.call_args.args[2], expected)


class ActualStaffingInputTests(unittest.TestCase):
    def test_counts_are_strict_and_bounded(self):
        for value in (0, 7, True, 1.0, "3"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                shifts.ActualNowInput(serving=value, payment=1)

    def test_confirmation_requires_a_calendar_date(self):
        for value in ("20261215", "2026-02-30", 0, f"{DAY.isoformat()}T12:00:00"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                shifts.ConfirmActualInput(date=value)
