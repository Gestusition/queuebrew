import io
import importlib
import json
import os
import unittest
from contextlib import redirect_stdout
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import bridge


class PollLimit:
    def __init__(self, limit=4):
        self.polls = 0
        self.limit = limit

    def is_set(self):
        return self.polls >= self.limit

    def wait(self, _):
        self.polls += 1
        return self.is_set()


class BridgeConnectionTest(unittest.TestCase):
    def test_blank_local_settings_use_the_same_defaults_as_compose(self):
        try:
            with patch.dict(os.environ, {"SERIAL_BAUD": "", "QUEUEBREW_API_URL": ""}):
                importlib.reload(bridge)
                self.assertEqual(bridge.API_URL, "http://127.0.0.1:8080")
                self.assertEqual(bridge.BAUD, 115200)
        finally:
            importlib.reload(bridge)

    def test_send_event_posts_without_an_api_key(self):
        event = {"arrivals": 1, "departures": 0, "eventId": "crossing-1"}
        with patch.object(bridge.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.status = 201
            bridge.send_event(event)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, f"{bridge.API_URL}/api/observations")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(json.loads(request.data), event)

    def test_no_card_waits_without_repeated_errors(self):
        output = io.StringIO()
        with patch.object(bridge, "PORT", ""), patch.object(bridge.list_ports, "comports", return_value=[]), \
                patch.object(bridge.serial, "Serial") as serial_port, redirect_stdout(output):
            bridge.main(PollLimit())
        self.assertEqual(output.getvalue().strip(), "No card detected. Waiting to plug in...")
        serial_port.assert_not_called()

    def test_plugging_in_after_waiting_connects_and_sends_a_crossing(self):
        port = SimpleNamespace(device="COM7", vid=0x2341)
        stop = Event()
        device = MagicMock()

        def crossing():
            stop.set()
            return b'{"arrivals":1,"departures":0}\n'

        device.readline.side_effect = crossing
        output = io.StringIO()
        with patch.object(bridge, "PORT", ""), \
                patch.object(bridge.list_ports, "comports", side_effect=[[], [port]]), \
                patch.object(bridge.serial, "Serial") as serial_port, \
                patch.object(bridge, "send_event") as send, redirect_stdout(output):
            serial_port.return_value.__enter__.return_value = device
            bridge.main(stop)
        self.assertIn("No card detected. Waiting to plug in...", output.getvalue())
        self.assertIn("Card connected on COM7", output.getvalue())
        serial_port.assert_called_once_with("COM7", bridge.BAUD, timeout=2)
        payload = send.call_args.args[0]
        self.assertEqual((payload["arrivals"], payload["departures"]), (1, 0))
        self.assertTrue(payload["eventId"])

    def test_heartbeat_rotates_the_stream_after_bad_counter_health(self):
        port = SimpleNamespace(device="COM7", vid=0x2341)
        stop = Event()
        lines = iter([
            b'{"heartbeat":true}', b'{"arrivals":1,"departures":0}',
            b'{"heartbeat":false}', b'{"heartbeat":true}', b'{"arrivals":0,"departures":1}', b"",
        ])
        device = MagicMock()

        def read_line():
            line = next(lines)
            if not line:
                stop.set()
            return line

        device.readline.side_effect = read_line
        with (
            patch.object(bridge, "PORT", ""),
            patch.object(bridge.list_ports, "comports", return_value=[port]),
            patch.object(bridge.serial, "Serial") as serial_port,
            patch.object(bridge, "post_heartbeat") as heartbeat,
            patch.object(bridge, "send_event") as crossing,
            redirect_stdout(io.StringIO()),
        ):
            serial_port.return_value.__enter__.return_value = device
            bridge.main(stop)
        self.assertEqual(heartbeat.call_count, 2)
        self.assertNotEqual(heartbeat.call_args_list[0].args, heartbeat.call_args_list[1].args)
        self.assertEqual(
            [call.args[0]["streamId"] for call in crossing.call_args_list],
            [call.args[0] for call in heartbeat.call_args_list],
        )

    def test_foreign_sketch_output_is_reported_once_and_not_sent(self):
        port = SimpleNamespace(device="COM4", vid=0x1A86)
        stop = Event()
        lines = iter([b"QueueBrew door sensor test\r\n", b"Commands: m, s, ?\r\n", b""])
        device = MagicMock()

        def read_line():
            line = next(lines)
            if not line:
                stop.set()
            return line

        device.readline.side_effect = read_line
        output = io.StringIO()
        with patch.object(bridge, "PORT", ""), patch.object(bridge.list_ports, "comports", return_value=[port]), \
                patch.object(bridge.serial, "Serial") as serial_port, \
                patch.object(bridge, "send_event") as send, redirect_stdout(output):
            serial_port.return_value.__enter__.return_value = device
            bridge.main(stop)
        self.assertEqual(output.getvalue().count("is not sending QueueBrew events"), 1)
        self.assertIn("Upload hardware/arduino/queuebrew_counter", output.getvalue())
        self.assertNotIn("Skipped event", output.getvalue())
        send.assert_not_called()

    def test_busy_port_reports_once_instead_of_claiming_no_card(self):
        port = SimpleNamespace(device="COM7", vid=0x2341)
        output = io.StringIO()
        with patch.object(bridge, "PORT", ""), patch.object(bridge.list_ports, "comports", return_value=[port]), \
                patch.object(bridge.serial, "Serial", side_effect=bridge.serial.SerialException("busy")), \
                redirect_stdout(output):
            bridge.main(PollLimit())
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertIn("port is unavailable", output.getvalue())
        self.assertNotIn("No card detected", output.getvalue())

    def test_multiple_candidates_require_an_explicit_port(self):
        ports = [SimpleNamespace(device="COM7", vid=0x2341), SimpleNamespace(device="COM8", vid=0x1A86)]
        with patch.object(bridge, "PORT", ""):
            selected, message = bridge.choose_port(ports)
            self.assertIsNone(selected)
            self.assertIn("Set SERIAL_PORT", message)
        with patch.object(bridge, "PORT", "COM8"):
            self.assertEqual(bridge.choose_port(ports)[0], "COM8")

    def test_unplugging_returns_to_quiet_waiting(self):
        port = SimpleNamespace(device="COM7", vid=0x2341)
        scans = iter([[port], [], [], [], []])
        device = MagicMock()
        device.readline.side_effect = bridge.serial.SerialException("disconnected")
        output = io.StringIO()
        with patch.object(bridge, "PORT", ""), \
                patch.object(bridge.list_ports, "comports", side_effect=lambda: next(scans)), \
                patch.object(bridge.serial, "Serial") as serial_port, redirect_stdout(output):
            serial_port.return_value.__enter__.return_value = device
            bridge.main(PollLimit())
        self.assertEqual(output.getvalue().count("No card detected. Waiting to plug in..."), 1)
        self.assertIn("Card connected on COM7", output.getvalue())


if __name__ == "__main__":
    unittest.main()
