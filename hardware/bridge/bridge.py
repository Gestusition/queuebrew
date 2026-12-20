import argparse
import http.client
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from threading import Event

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # The virtual circuit does not need pyserial.
    serial = None
    list_ports = None

PORT = os.getenv("SERIAL_PORT", "").strip()
BAUD = int(os.getenv("SERIAL_BAUD") or "115200")
API_URL = (os.getenv("QUEUEBREW_API_URL") or "http://127.0.0.1:8080").rstrip("/")
SENSOR_TOKEN = os.getenv("SENSOR_TOKEN", "").strip()
# Connection failures while the API starts or restarts; RemoteDisconnected is not a URLError.
NETWORK_ERRORS = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException)
# Arduino, Arduino.org, CH340, and FTDI USB vendor IDs; extend with SERIAL_VENDOR_IDS=0x1234,0x5678.
VENDOR_IDS = {0x2341, 0x2A03, 0x1A86, 0x0403} | {
    int(item, 16) for item in os.getenv("SERIAL_VENDOR_IDS", "").replace(" ", "").split(",") if item
}


def send_event(event: dict) -> None:
    if set(event) - {"capturedAt", "streamId"} != {"arrivals", "departures", "eventId"}:
        raise ValueError("Unexpected sensor event fields")
    arrivals, departures = event["arrivals"], event["departures"]
    if (
        not isinstance(arrivals, int)
        or not isinstance(departures, int)
        or (arrivals, departures) not in ((1, 0), (0, 1))
    ):
        raise ValueError("Invalid directional count")
    post_observation(event)


def api_request(path: str, body: dict | None = None):
    headers = {"X-Sensor-Token": SENSOR_TOKEN} if SENSOR_TOKEN else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    return urllib.request.Request(
        f"{API_URL}{path}",
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers=headers,
        method="POST" if body is not None else "GET",
    )


def post_json(path: str, body: dict) -> None:
    with urllib.request.urlopen(api_request(path, body), timeout=5) as response:
        if response.status not in (200, 201):
            raise RuntimeError(f"API returned {response.status}")


def post_observation(body: dict) -> None:
    post_json("/api/observations", body)


def post_heartbeat(stream_id: str) -> None:
    post_json("/api/observations/heartbeat", {"streamId": stream_id})


def post_entries(body: dict) -> None:
    post_json("/api/simulation/observations", body)


def post_occupancy(body: dict) -> None:
    post_json("/api/simulation/occupancy", body)


def post_payments(body: dict) -> None:
    post_json("/api/simulation/payments", body)


def deliver(body: dict, label: str, send=None) -> bool:
    """Send one request with bounded retries; the event id stays the same across retries."""
    for attempt in range(5):
        try:
            (send or post_observation)(body)
            print(f"Accepted: {label}", flush=True)
            return True
        except NETWORK_ERRORS as error:
            if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                print(f"Skipped event: API returned {error.code}", flush=True)
                return False
            if attempt == 4:
                print(f"Skipped event: {error}", flush=True)
                return False
            time.sleep(0.5 * (attempt + 1))
    return False


def choose_port(ports) -> tuple[str | None, str]:
    if PORT:
        selected = next((port.device for port in ports if port.device.lower() == PORT.lower()), None)
        return selected, "No card detected. Waiting to plug in..."
    candidates = [port.device for port in ports if port.vid in VENDOR_IDS]
    if len(candidates) == 1:
        return candidates[0], ""
    if len(candidates) > 1:
        return None, "Multiple possible cards detected. Set SERIAL_PORT to select the Nano."
    return None, "No card detected. Waiting to plug in..."


def main(stop: Event | None = None) -> None:
    if serial is None:
        raise SystemExit("Install the bridge dependency first: python -m pip install -r hardware/bridge/requirements.txt")
    stop = stop or Event()
    last_message = None

    def announce(message: str) -> None:
        nonlocal last_message
        if message != last_message:
            print(message, flush=True)
            last_message = message

    while not stop.is_set():
        port, message = choose_port(list_ports.comports())
        if port is None:
            announce(message)
            stop.wait(1)
            continue
        try:
            with serial.Serial(port, BAUD, timeout=2) as device:
                announce(f"Card connected on {port}. Sensor bridge -> {API_URL}")
                warned_foreign_output = False
                stream_id = str(uuid.uuid4())
                while not stop.is_set():
                    raw = device.readline().decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    if not raw.startswith("{"):
                        # Another sketch (or a baud mismatch) is talking; nothing will be counted.
                        if not warned_foreign_output:
                            print(
                                f"Card on {port} is not sending QueueBrew events (got {raw[:60]!r}). "
                                "Upload hardware/arduino/queuebrew_counter and check SERIAL_BAUD.",
                                flush=True,
                            )
                            warned_foreign_output = True
                        continue
                    try:
                        event = json.loads(raw)
                        if not isinstance(event, dict):
                            raise ValueError("Expected a counter object")
                        if set(event) == {"heartbeat"} and type(event["heartbeat"]) is bool:
                            if event["heartbeat"]:
                                post_heartbeat(stream_id)
                            else:
                                stream_id = str(uuid.uuid4())
                            continue
                        event["eventId"] = str(uuid.uuid4())
                        event["capturedAt"] = datetime.now(UTC).isoformat()
                        event["streamId"] = stream_id
                        for attempt in range(5):
                            try:
                                send_event(event)
                                print(f"Accepted: {raw}", flush=True)
                                break
                            except NETWORK_ERRORS:
                                if attempt == 4:
                                    raise
                                time.sleep(0.5 * (attempt + 1))
                    except (ValueError, json.JSONDecodeError, RuntimeError, *NETWORK_ERRORS) as error:
                        stream_id = str(uuid.uuid4())
                        print(f"Skipped event: {error}", flush=True)
        except serial.SerialException:
            if any(item.device.lower() == port.lower() for item in list_ports.comports()):
                announce(f"Card detected on {port}, but its port is unavailable. Close Serial Monitor or other bridges; waiting...")
            else:
                announce("No card detected. Waiting to plug in...")
            stop.wait(1)


def fetch_json(path: str) -> dict:
    with urllib.request.urlopen(api_request(path), timeout=15) as response:
        return json.loads(response.read())


def run_simulation(stop: Event | None = None, poll_seconds: float = 0.5) -> None:
    """Drive the virtual circuit from the API's simulated clock and post its entries and payments."""
    from virtual_circuit import ProfileError, VirtualCircuit  # noqa: PLC0415

    stop = stop or Event()
    circuit = None
    epoch = None
    plan = None
    profile_checked = 0.0
    last_message = None

    def announce(message: str) -> None:
        nonlocal last_message
        if message != last_message:
            print(message, flush=True)
            last_message = message

    while not stop.is_set():
        try:
            if circuit is None or time.monotonic() - profile_checked > 30:
                profile = fetch_json("/api/config")["profile"]
                profile_checked = time.monotonic()
                if circuit is None:
                    circuit = VirtualCircuit(profile)
                else:
                    circuit.apply_profile(profile)
            status = fetch_json("/api/simulation/clock")
        except ProfileError as error:
            # During `bun run dev` an API from the previous run can answer until Compose replaces it.
            announce(f"Waiting for the API to finish starting: {error}.")
            stop.wait(2)
            continue
        except urllib.error.HTTPError as error:
            if error.code == 409:
                announce("Virtual circuit idle: simulation mode is off. Turn it on in Admin settings.")
                epoch = None
                stop.wait(5)
                continue
            elif error.code == 401:
                announce("The API rejected the sensor token. Set the same SENSOR_TOKEN for the API and bridge.")
            else:
                announce(f"Simulation clock unavailable (HTTP {error.code}); waiting...")
            stop.wait(2)
            continue
        except (ValueError, *NETWORK_ERRORS):
            announce(f"Waiting for the API at {API_URL}...")
            stop.wait(2)
            continue

        clock = datetime.fromisoformat(status["clock"].replace("Z", "+00:00")).astimezone(UTC)
        if epoch != status["epoch"] or circuit.clock is None or clock < circuit.clock:
            # A new day or a clock jump: whoever is still in line leaves without paying.
            circuit.reset(clock)
            plan = None
            epoch = status["epoch"]
            announce(f"Virtual circuit running at {status['speed']:g}x from {status['localClock'][:16]}")
        if status.get("shiftPlan", []) != plan:
            plan = status.get("shiftPlan", [])
            circuit.set_plan(plan)
        entries = circuit.advance(clock)
        exits = circuit.take_exits()
        if entries or exits:
            # One batch per poll keeps API load bounded at high speeds; each crossing keeps its own time.
            crossings = sorted(
                [
                    *[{"recordedAt": moment.isoformat(), "arrivals": 1} for moment in entries],
                    *[{"recordedAt": moment.isoformat(), "arrivals": 0, "departures": 1} for moment in exits],
                ],
                key=lambda item: item["recordedAt"],
            )
            last_time = crossings[-1]["recordedAt"][11:19]
            batch = {"eventId": str(uuid.uuid4()), "entries": crossings, "simulationEpoch": epoch}
            deliver(batch, f"{len(entries)} entries, {len(exits)} exits up to {last_time} UTC", post_entries)
        payments = circuit.take_payments()
        if payments:
            # Posted after the entries so every payment has its entry recorded first.
            batch = {
                "eventId": str(uuid.uuid4()),
                "payments": [{"paidAt": moment.isoformat(), "partySize": 1} for moment in payments],
            }
            deliver(batch, f"{len(payments)} payment(s)", post_payments)
        hours = circuit.take_occupancy_hours()
        if hours:
            deliver({"simulationEpoch": epoch, "hours": hours}, "simulated occupancy", post_occupancy)
        stop.wait(poll_seconds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="QueueBrew sensor bridge")
    parser.add_argument("--simulate", action="store_true", help="run the virtual circuit instead of a USB card")
    options = parser.parse_args()
    try:
        if options.simulate or os.getenv("SENSOR_SOURCE", "").strip().lower() == "simulation":
            run_simulation()
        else:
            main()
    except KeyboardInterrupt:
        pass
