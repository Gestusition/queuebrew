import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import patch

import bridge
from virtual_circuit import ProfileError, VirtualCircuit

PROFILE = json.loads(
    (Path(__file__).resolve().parents[2] / "services" / "backend" / "cafeteria.default.json").read_text(encoding="utf-8")
)
# Monday 2026-11-16 in Istanbul (UTC+3): service runs 11:30-15:00 local, 08:30-12:00 UTC.
MONDAY_OPEN = datetime(2026, 11, 16, 8, 0, tzinfo=UTC)
# The recommended IE plan S4 at one serving counter: 4 people 12:00-12:30 (two at soup and side dish,
# two at the main dish), 3 people 12:30-13:00 (the extra one at the main dish), a second cashier
# 12:00-12:30.
PLAN_S4 = [
    {"station": "serving", "start": "12:00", "end": "12:30", "staff": 4},
    {"station": "serving", "start": "12:30", "end": "13:00", "staff": 3},
    {"station": "payment", "start": "12:00", "end": "12:30", "staff": 2},
]
# The layout before the serving counter: three separate stations.
THREE_STATIONS = [
    {"id": "soup", "name": "Soup and rice", "serviceSeconds": 14.82, "serviceSdSeconds": 2.69, "staff": 1},
    {"id": "main", "name": "Main dish", "serviceSeconds": 19.26, "serviceSdSeconds": 4.0, "staff": 1},
    {"id": "payment", "name": "Payment", "serviceSeconds": 13.62, "serviceSdSeconds": 6.85, "staff": 1},
]


def quiet_sensors(profile: dict) -> dict:
    return {**profile, "sensorMissRate": 0.0, "sensorDoubleCountRate": 0.0}


def run_day(profile: dict, seed: int = 7, plan: list[dict] | None = None, hours: float = 6):
    circuit = VirtualCircuit(profile, seed=seed)
    circuit.reset(MONDAY_OPEN)
    circuit.set_plan(plan or [])
    entries = circuit.advance(MONDAY_OPEN + timedelta(hours=hours))
    return circuit, entries


def mean_line_wait(entries: list[datetime], payments: list[datetime]) -> float:
    """Minutes from entry to payment, first in, first out, with quiet sensors."""
    return sum((paid - entered).total_seconds() for entered, paid in zip(entries, payments, strict=True)) / 60 / len(
        payments
    )


class VirtualCircuitTest(unittest.TestCase):
    def test_occupancy_uses_actual_people_and_excludes_an_incomplete_hour(self):
        profile = {**PROFILE, "sensorMissRate": 1, "sensorDoubleCountRate": 0}
        circuit = VirtualCircuit(profile, seed=1)
        circuit.reset(MONDAY_OPEN + timedelta(minutes=5))
        end_of_partial_hour = MONDAY_OPEN + timedelta(minutes=30)
        self.assertEqual(circuit.advance(end_of_partial_hour), [])
        self.assertEqual(circuit.take_occupancy_hours(), [])
        self.assertEqual(circuit.advance(end_of_partial_hour + timedelta(hours=1)), [])
        [hour] = circuit.take_occupancy_hours()
        self.assertEqual(hour["start"], end_of_partial_hour.astimezone(circuit.zone).isoformat())
        self.assertGreater(hour["peakPeople"], 0)

    def test_a_monday_matches_the_profile_demand_and_everyone_pays(self):
        circuit, entries = run_day(quiet_sensors(PROFILE), plan=PLAN_S4)
        # Monday expects 500 customers; a Poisson day stays well within +/-15%.
        self.assertGreater(len(entries), 425)
        self.assertLess(len(entries), 575)
        self.assertEqual(len(circuit.take_payments()), len(entries))
        self.assertEqual(circuit.people_in_line, 0)

    def test_entries_follow_the_interval_weights(self):
        _, entries = run_day(quiet_sensors(PROFILE))
        peak = sum(1 for moment in entries if moment.hour == 9)  # 12:00-13:00 local
        late = sum(1 for moment in entries if moment.hour == 11)  # 14:00-15:00 local
        self.assertGreater(peak, late * 5)

    def test_entries_are_time_ordered_and_inside_service_hours(self):
        _, entries = run_day(quiet_sensors(PROFILE))
        self.assertEqual(entries, sorted(entries))
        self.assertGreaterEqual(entries[0], datetime(2026, 11, 16, 8, 30, tzinfo=UTC))

    def test_the_shift_plan_shortens_the_line(self):
        current = run_day(quiet_sensors(PROFILE), seed=3)
        staffed = run_day(quiet_sensors(PROFILE), seed=3, plan=PLAN_S4)
        current_wait = mean_line_wait(current[1], current[0].take_payments())
        staffed_wait = mean_line_wait(staffed[1], staffed[0].take_payments())
        # IE Arena results: about 19 minutes with one staff member per station, under 2 with S4.
        self.assertGreater(current_wait, 8)
        self.assertLess(staffed_wait, current_wait / 3)

    def test_staff_follow_the_plan_by_time(self):
        circuit = VirtualCircuit(quiet_sensors(PROFILE), seed=1)
        circuit.reset(MONDAY_OPEN)
        circuit.set_plan(PLAN_S4)
        self.assertEqual([step.staff for step in circuit.steps], [1, 1, 1])
        circuit.advance(MONDAY_OPEN + timedelta(hours=1, minutes=15))  # 12:15 local
        self.assertEqual([step.staff for step in circuit.steps], [2, 2, 2])
        circuit.advance(MONDAY_OPEN + timedelta(hours=1, minutes=45))  # 12:45 local
        self.assertEqual([step.staff for step in circuit.steps], [1, 2, 1])
        circuit.advance(MONDAY_OPEN + timedelta(hours=2, minutes=15))  # 13:15 local
        self.assertEqual([step.staff for step in circuit.steps], [1, 1, 1])

    def test_a_plan_saved_mid_day_takes_effect_at_once(self):
        circuit = VirtualCircuit(quiet_sensors(PROFILE), seed=1)
        circuit.reset(MONDAY_OPEN)
        circuit.advance(MONDAY_OPEN + timedelta(hours=1, minutes=10))
        circuit.set_plan([{"station": "serving", "start": "11:00", "end": "14:00", "staff": 5}])
        self.assertEqual([step.staff for step in circuit.steps[:2]], [2, 3])

    def test_a_lone_counter_worker_serves_both_steps_in_turn(self):
        def mean_wait(serving: int) -> float:
            profile = quiet_sensors(PROFILE)
            profile["stations"] = [{**profile["stations"][0], "staff": serving}, profile["stations"][1]]
            circuit, entries = run_day(profile, seed=4)
            return mean_line_wait(entries, circuit.take_payments())

        # One person doing soup and the main dish for each customer is far slower than two.
        self.assertGreater(mean_wait(1), 2 * mean_wait(2))

    def test_weekend_has_no_customers(self):
        saturday = datetime(2026, 11, 21, 8, 0, tzinfo=UTC)
        circuit = VirtualCircuit(quiet_sensors(PROFILE), seed=1)
        circuit.reset(saturday)
        self.assertEqual(circuit.advance(saturday + timedelta(hours=8)), [])

    def test_sensor_noise_misses_and_double_counts_but_payments_do_not(self):
        # More misses than double counts, so the noisy count cannot match payments by chance.
        noisy = {**PROFILE, "sensorMissRate": 0.2, "sensorDoubleCountRate": 0.05}
        quiet_circuit, quiet_entries = run_day(quiet_sensors(PROFILE), seed=11, plan=PLAN_S4)
        noisy_circuit, noisy_entries = run_day(noisy, seed=11, plan=PLAN_S4)
        payments = noisy_circuit.take_payments()
        self.assertNotEqual(len(noisy_entries), len(payments))
        self.assertGreater(len(payments), 400)
        self.assertEqual(len(quiet_circuit.take_payments()), len(quiet_entries))

    def test_payments_are_time_ordered_and_cleared_once_taken(self):
        circuit, _ = run_day(quiet_sensors(PROFILE))
        payments = circuit.take_payments()
        self.assertEqual(payments, sorted(payments))
        self.assertEqual(circuit.take_payments(), [], "taken payments are cleared")

    def test_customers_still_in_line_at_a_reset_do_not_pay(self):
        circuit, _ = run_day(quiet_sensors(PROFILE), seed=5, hours=1.75)
        self.assertGreater(circuit.people_in_line, 0)
        circuit.take_payments()
        circuit.reset(MONDAY_OPEN + timedelta(hours=1, minutes=45))
        self.assertEqual(circuit.people_in_line, 0)
        self.assertEqual(circuit.take_payments(), [])


class SimulationBridgeTest(unittest.TestCase):
    def test_simulation_posts_entries_and_payments_with_simulated_time(self):
        clock = MONDAY_OPEN + timedelta(hours=1)
        stop = Event()
        posted = []
        paid = []
        occupancy = []
        responses = iter([
            {"profile": quiet_sensors(PROFILE)},
            {"clock": MONDAY_OPEN.isoformat(), "epoch": 7, "speed": 60, "localClock": "2026-11-16T11:00", "shiftPlan": []},
            {"clock": clock.isoformat(), "epoch": 7, "speed": 60, "localClock": "2026-11-16T12:00", "shiftPlan": PLAN_S4},
        ])

        def fake_fetch(_path):
            try:
                return next(responses)
            except StopIteration:
                stop.set()
                return {"clock": clock.isoformat(), "epoch": 7, "speed": 60, "localClock": "", "shiftPlan": PLAN_S4}

        with patch.object(bridge, "fetch_json", side_effect=fake_fetch), \
                patch.object(bridge, "post_entries", side_effect=posted.append), \
                patch.object(bridge, "post_payments", side_effect=paid.append), \
                patch.object(bridge, "post_occupancy", side_effect=occupancy.append), \
                patch("builtins.print"):
            bridge.run_simulation(stop, poll_seconds=0)
        self.assertEqual(len(posted), 1)
        batch = posted[0]
        self.assertEqual(set(batch), {"eventId", "entries", "simulationEpoch"})
        self.assertEqual(batch["simulationEpoch"], 7)
        self.assertGreater(len(batch["entries"]), 50)
        self.assertTrue(
            all(item["arrivals"] == 1 or (item["arrivals"] == 0 and item.get("departures") == 1) for item in batch["entries"])
        )
        self.assertGreater(sum(1 for item in batch["entries"] if item["arrivals"] == 1), 50)
        self.assertGreater(sum(1 for item in batch["entries"] if item.get("departures") == 1), 0)
        times = [datetime.fromisoformat(item["recordedAt"]) for item in batch["entries"]]
        self.assertEqual(times, sorted(times))
        self.assertGreater(len(set(times)), 50, "each entry keeps its own time")
        self.assertLessEqual(times[-1], clock)

        # Payments go in one batch per poll, after the entries, with simulated times.
        self.assertEqual(len(paid), 1)
        payments = paid[0]
        self.assertEqual(set(payments), {"eventId", "payments"})
        self.assertTrue(all(item["partySize"] == 1 for item in payments["payments"]))
        paid_times = [datetime.fromisoformat(item["paidAt"]) for item in payments["payments"]]
        self.assertEqual(paid_times, sorted(paid_times))
        self.assertLessEqual(paid_times[-1], clock)
        self.assertEqual(occupancy[0]["simulationEpoch"], 7)
        self.assertGreater(occupancy[0]["hours"][0]["peakPeople"], 0)


class SimulationStartupTest(unittest.TestCase):
    def test_an_outdated_profile_is_refused_without_changing_the_circuit(self):
        circuit = VirtualCircuit(quiet_sensors(PROFILE), seed=1)
        with self.assertRaises(ProfileError):
            circuit.apply_profile({**PROFILE, "stations": THREE_STATIONS})
        self.assertEqual([step.items for step in circuit.steps], [[(6.1, 1.42), (8.72, 2.28)], [(19.26, 4.0)], [(13.62, 6.85)]])
        with self.assertRaises(ProfileError):
            VirtualCircuit({key: value for key, value in PROFILE.items() if key != "dailyCustomers"})

    def test_the_circuit_waits_while_an_older_api_still_answers(self):
        # `bun run dev` starts the circuit while Compose may still serve the previous API image.
        clock = MONDAY_OPEN + timedelta(hours=1)
        stop = Event()
        posted = []
        printed = []
        outdated = {**PROFILE, "stations": THREE_STATIONS}
        responses = iter([
            {"profile": outdated},
            {"profile": quiet_sensors(PROFILE)},
            {"clock": MONDAY_OPEN.isoformat(), "epoch": 0, "speed": 60, "localClock": "2026-11-16T11:00", "shiftPlan": []},
            {"clock": clock.isoformat(), "epoch": 0, "speed": 60, "localClock": "2026-11-16T12:00", "shiftPlan": []},
        ])

        def fake_fetch(_path):
            try:
                return next(responses)
            except StopIteration:
                stop.set()
                return {"clock": clock.isoformat(), "epoch": 0, "speed": 60, "localClock": "", "shiftPlan": []}

        with patch.object(bridge, "fetch_json", side_effect=fake_fetch),                 patch.object(bridge, "post_entries", side_effect=posted.append),                 patch.object(bridge, "post_payments"),                 patch.object(bridge, "post_occupancy"),                 patch("builtins.print", side_effect=lambda *args, **_: printed.append(" ".join(map(str, args)))),                 patch.object(stop, "wait", return_value=False):
            bridge.run_simulation(stop, poll_seconds=0)
        self.assertTrue(any("Waiting for the API to finish starting" in line for line in printed))
        self.assertEqual(len(posted), 1, "the circuit runs once the current profile arrives")

    def test_a_dropped_connection_while_the_api_starts_is_retried(self):
        import http.client

        stop = Event()
        calls = []

        def flaky_fetch(path):
            calls.append(path)
            if len(calls) == 1:
                raise http.client.RemoteDisconnected("Remote end closed connection without response")
            stop.set()
            raise bridge.urllib.error.URLError("refused")

        with patch.object(bridge, "fetch_json", side_effect=flaky_fetch), patch("builtins.print"), \
                patch.object(stop, "wait", return_value=False):
            bridge.run_simulation(stop, poll_seconds=0)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
