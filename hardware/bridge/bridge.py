import json
import os
import time
import urllib.error
import urllib.request
import uuid
from threading import Event

import serial
from serial.tools import list_ports

PORT = os.getenv("SERIAL_PORT", "").strip()
BAUD = int(os.getenv("SERIAL_BAUD") or "115200")
API_URL = (os.getenv("QUEUEBREW_API_URL") or "http://127.0.0.1:8080").rstrip("/")
SENSOR_TOKEN = os.getenv("SENSOR_TOKEN", "").strip()
# Arduino, Arduino.org, CH340, and FTDI USB vendor IDs; extend with SERIAL_VENDOR_IDS=0x1234,0x5678.
VENDOR_IDS = {0x2341, 0x2A03, 0x1A86, 0x0403} | {
    int(item, 16) for item in os.getenv("SERIAL_VENDOR_IDS", "").replace(" ", "").split(",") if item
}


def send_event(event: dict) -> None:
    if set(event) != {"arrivals", "departures", "eventId"}:
        raise ValueError("Unexpected sensor event fields")
    arrivals, departures = event["arrivals"], event["departures"]
    if (
        not isinstance(arrivals, int)
        or not isinstance(departures, int)
        or (arrivals, departures) not in ((1, 0), (0, 1))
    ):
        raise ValueError("Invalid directional count")
    request = urllib.request.Request(
        f"{API_URL}/api/observations",
        data=json.dumps(event).encode("utf-8"),
        headers={"Content-Type": "application/json", **({"X-Sensor-Token": SENSOR_TOKEN} if SENSOR_TOKEN else {})},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        if response.status not in (200, 201):
            raise RuntimeError(f"API returned {response.status}")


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
                while not stop.is_set():
                    raw = device.readline().decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    try:
                        event = json.loads(raw)
                        event["eventId"] = str(uuid.uuid4())
                        for attempt in range(5):
                            try:
                                send_event(event)
                                print(f"Accepted: {raw}", flush=True)
                                break
                            except (urllib.error.URLError, TimeoutError):
                                if attempt == 4:
                                    raise
                                time.sleep(0.5 * (attempt + 1))
                    except (ValueError, json.JSONDecodeError, urllib.error.URLError, RuntimeError) as error:
                        print(f"Skipped event: {error}", flush=True)
        except serial.SerialException:
            if any(item.device.lower() == port.lower() for item in list_ports.comports()):
                announce(f"Card detected on {port}, but its port is unavailable. Close Serial Monitor or other bridges; waiting...")
            else:
                announce("No card detected. Waiting to plug in...")
            stop.wait(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
