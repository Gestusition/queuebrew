import json
import os
import time
import urllib.error
import urllib.request
import uuid

import serial

PORT = os.getenv("SERIAL_PORT", "COM3")
BAUD = int(os.getenv("SERIAL_BAUD", "115200"))
API_URL = os.getenv("QUEUEBREW_API_URL", "http://127.0.0.1:8080").rstrip("/")
API_KEY = os.getenv("SENSOR_API_KEY", "queuebrew-local-sensor")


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
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        if response.status not in (200, 201):
            raise RuntimeError(f"API returned {response.status}")


def main() -> None:
    print(f"QueueBrew sensor bridge: {PORT} -> {API_URL}")
    while True:
        try:
            with serial.Serial(PORT, BAUD, timeout=2) as device:
                while True:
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
        except serial.SerialException as error:
            print(f"Serial unavailable: {error}; retrying", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
