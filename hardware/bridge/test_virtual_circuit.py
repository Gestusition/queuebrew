import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import patch

import bridge
from virtual_circuit import VirtualCircuit

PROFILE = json.loads(
    (Path(__file__).resolve().parents[2] / "services" / "backend" / "cafeteria.default.json").read_text(encoding="utf-8")
)
# Monday 2026-11-16 in Istanbul (UTC+3): service runs 11:30-15:00 local, 08:30-12:00 UTC.
MONDAY_OPEN = datetime(2026, 11, 16, 8, 0, tzinfo=UTC)


def quiet_sensors(profile: dict) -> dict:
    return {**profile, "sensorMissRate": 0.0, "sensorDoubleCountRate": 0.0}


class VirtualCircuitTest(unittest.TestCase):
    def run_day(self, profile: dict, seed: int = 7):
        circuit = VirtualCircuit(profile, seed=seed)
        circuit.reset(MONDAY_OPEN)
        readings = circuit.advance(MONDAY_OPEN + timedelta(hours=6))
        return circuit, readings

    def test_a_monday_matches_the_profile_demand_and_everyone_leaves(self):
        circuit, readings = self.run_day(quiet_sensors(PROFILE))
        arrivals = sum(item[1] for item in readings)
        departures = sum(item[2] for item in readings)
        # Monday expects 500 customers; a Poisson day stays well within +/-15%.
        self.assertGreater(arrivals, 425)
        self.assertLess(arrivals, 575)
        self.assertEqual(arrivals, departures)
        self.assertEqual(circuit.people_inside, 0)

    def test_arrivals_follow_the_interval_weights(self):
        _, readings = self.run_day(quiet_sensors(PROFILE))
        peak = sum(1 for moment, arrived, _ in readings if arrived and moment.hour == 9)  # 12:00-13:00 local
        late = sum(1 for moment, arrived, _ in readings if arrived and moment.hour == 11)  # 14:00-15:00 local
        self.assertGreater(peak, late * 5)

    def test_readings_are_time_ordered_and_inside_service_hours(self):
        _, readings = self.run_day(quiet_sensors(PROFILE))
        moments = [moment for moment, _, _ in readings]
        self.assertEqual(moments, sorted(moments))
        first_arrival = min(moment for moment, arrived, _ in readings if arrived)
        self.assertGreaterEqual(first_arrival, datetime(2026, 11, 16, 8, 30, tzinfo=UTC))

    def test_more_servers_shorten_the_queue(self):
        def peak_inside(servers: int) -> int:
            profile = quiet_sensors(PROFILE)
            profile["stations"] = [{**station, "servers": servers} for station in profile["stations"]]
            circuit = VirtualCircuit(profile, seed=3)
            circuit.reset(MONDAY_OPEN)
            highest = 0
            for minute in range(0, 360, 2):
                circuit.advance(MONDAY_OPEN + timedelta(minutes=minute))
                highest = max(highest, circuit.people_inside)
            return highest

        self.assertLess(peak_inside(2), peak_inside(1))

    def test_weekend_has_no_customers(self):
        saturday = datetime(2026, 11, 21, 8, 0, tzinfo=UTC)
        circuit = VirtualCircuit(quiet_sensors(PROFILE), seed=1)
        circuit.reset(saturday)
        self.assertEqual(circuit.advance(saturday + timedelta(hours=8)), [])

    def test_sensor_noise_misses_and_double_counts(self):
        noisy = {**PROFILE, "sensorMissRate": 0.2, "sensorDoubleCountRate": 0.2}
        _, readings = self.run_day(noisy)
        arrivals = sum(item[1] for item in readings)
        departures = sum(item[2] for item in readings)
        self.assertNotEqual(arrivals, departures)

    def test_every_customer_who_finishes_pays_once_in_time_order(self):
        circuit, readings = self.run_day(quiet_sensors(PROFILE))
        payments = circuit.take_payments()
        departures = [moment for moment, _, departed in readings if departed]
        self.assertEqual(payments, departures)
        self.assertEqual(payments, sorted(payments))
        self.assertEqual(circuit.take_payments(), [], "taken payments are cleared")

    def test_payments_ignore_sensor_noise(self):
        noisy = {**PROFILE, "sensorMissRate": 0.3, "sensorDoubleCountRate": 0.2}
        quiet_circuit, quiet_readings = self.run_day(quiet_sensors(PROFILE), seed=11)
        noisy_circuit, _ = self.run_day(noisy, seed=11)
        quiet_arrivals = sum(item[1] for item in quiet_readings)
        # Everyone who arrives pays exactly once, whatever the sensors miss or double count.
        self.assertEqual(len(quiet_circuit.take_payments()), quiet_arrivals)
        self.assertGreater(len(noisy_circuit.take_payments()), 400)

    def test_customers_sent_home_at_closing_do_not_pay(self):
        circuit = VirtualCircuit(quiet_sensors(PROFILE), seed=5)
        circuit.reset(MONDAY_OPEN)
        circuit.advance(MONDAY_OPEN + timedelta(hours=1, minutes=45))
        paid = len(circuit.take_payments())
        circuit.close_day(MONDAY_OPEN + timedelta(hours=1, minutes=45))
        self.assertGreater(paid, 0)
        self.assertEqual(circuit.take_payments(), [])

    def test_closing_the_day_reports_departures_for_everyone_inside(self):
        circuit = VirtualCircuit(quiet_sensors(PROFILE), seed=5)
        circuit.reset(MONDAY_OPEN)
        circuit.advance(MONDAY_OPEN + timedelta(hours=1, minutes=45))
        inside = circuit.people_inside
        self.assertGreater(inside, 0)
        readings = circuit.close_day(MONDAY_OPEN + timedelta(hours=1, minutes=45))
        self.assertEqual(sum(item[2] for item in readings), inside)
        self.assertEqual(circuit.people_inside, 0)


class SimulationBridgeTest(unittest.TestCase):
    def test_simulation_posts_aggregated_crossings_with_simulated_time(self):
        clock = MONDAY_OPEN + timedelta(hours=1)
        stop = Event()
        posted = []
        paid = []
        responses = iter([
            {"profile": quiet_sensors(PROFILE)},
            {"clock": MONDAY_OPEN.isoformat(), "epoch": 0, "speed": 60, "localClock": "2026-11-16T11:00"},
            {"clock": clock.isoformat(), "epoch": 0, "speed": 60, "localClock": "2026-11-16T12:00"},
        ])

        def fake_fetch(_path):
            try:
                return next(responses)
            except StopIteration:
                stop.set()
                return {"clock": clock.isoformat(), "epoch": 0, "speed": 60, "localClock": ""}

        with patch.object(bridge, "fetch_json", side_effect=fake_fetch), \
                patch.object(bridge, "post_observation", side_effect=posted.append), \
                patch.object(bridge, "post_payments", side_effect=paid.append), \
                patch("builtins.print"):
            bridge.run_simulation(stop, poll_seconds=0)
        self.assertEqual(len(posted), 1)
        body = posted[0]
        self.assertEqual(set(body), {"arrivals", "departures", "eventId", "source", "recordedAt"})
        self.assertEqual(body["source"], "simulation")
        self.assertGreater(body["arrivals"], 50)
        self.assertLessEqual(datetime.fromisoformat(body["recordedAt"]), clock)

        # Payments go in one batch per poll, after the crossings, with simulated times.
        self.assertEqual(len(paid), 1)
        batch = paid[0]
        self.assertEqual(set(batch), {"eventId", "payments"})
        self.assertEqual(len(batch["payments"]), body["departures"])
        self.assertTrue(all(item["partySize"] == 1 for item in batch["payments"]))
        times = [datetime.fromisoformat(item["paidAt"]) for item in batch["payments"]]
        self.assertEqual(times, sorted(times))
        self.assertLessEqual(times[-1], clock)


class SimulationStartupTest(unittest.TestCase):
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

        with patch.object(bridge, "fetch_json", side_effect=flaky_fetch), patch("builtins.print"),                 patch.object(stop, "wait", return_value=False):
            bridge.run_simulation(stop, poll_seconds=0)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
