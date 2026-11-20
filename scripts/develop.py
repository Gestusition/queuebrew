"""Run Docker development services and the host sensor bridge together.

Options:
  --lan       Publish the ticket, staff, and admin apps on this computer's network
              addresses so phones on the same network can open them.
  --simulate  Replace the USB card with the virtual circuit and keep its records
              in a separate SQLite directory (data-simulation/).
"""

import argparse
import importlib.util
import os
import socket
import subprocess
import sys
from pathlib import Path
from threading import Event, Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hardware" / "bridge"))
from dev import stop_process, watch_bridge

COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.dev.yaml"]
SURFACES = (("Ticket", 3000), ("Staff", 3001), ("Admin", 3002))


def lan_addresses() -> list[str]:
    addresses = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # Connecting a UDP socket sends nothing; it only selects the outgoing interface.
            probe.connect(("192.0.2.1", 9))
            addresses.add(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(info[4][0])
    except OSError:
        pass
    return sorted(address for address in addresses if not address.startswith(("127.", "169.254.")))


def load_env_file(path: Path) -> None:
    """Give the host bridge the same .env values Compose reads (process variables win)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lan", action="store_true", help="publish the web apps on the local network")
    parser.add_argument("--simulate", action="store_true", help="run the virtual circuit instead of the USB bridge")
    options = parser.parse_args()

    if not options.simulate and importlib.util.find_spec("serial") is None:
        print("Install the bridge dependency first: python -m pip install -r hardware/bridge/requirements.txt", flush=True)
        return 1

    load_env_file(ROOT / ".env")
    environment = os.environ.copy()
    hosts = ["localhost"]
    if options.lan:
        addresses = lan_addresses()
        environment["BIND_HOST"] = "0.0.0.0"
        environment["ALLOWED_DEV_ORIGINS"] = ",".join(addresses)
        hosts += addresses
        print("LAN mode publishes the web apps to every device on this network. Use it on trusted networks only.", flush=True)
    if options.simulate:
        environment["QUEUEBREW_MODE"] = "simulation"
        environment["SQLITE_DATA_DIR"] = environment.get("SIMULATION_DATA_DIR") or "./data-simulation"
        print(f"Simulation mode stores records in {environment['SQLITE_DATA_DIR']}.", flush=True)
    for host in hosts:
        print("  " + "   ".join(f"{name}: http://{host}:{port}" for name, port in SURFACES), flush=True)

    stop = Event()
    bridge_args = ["--simulate"] if options.simulate else []
    bridge = Thread(target=watch_bridge, args=(ROOT / "hardware" / "bridge" / "bridge.py", stop, bridge_args))
    compose = subprocess.Popen(
        COMPOSE + ["up", "--build", "--watch", "--force-recreate", "--remove-orphans"], cwd=ROOT, env=environment
    )
    bridge.start()
    try:
        return compose.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        bridge.join(timeout=5)
        stop_process(compose)
        subprocess.run(COMPOSE + ["down", "--remove-orphans"], cwd=ROOT, env=environment, check=False)


if __name__ == "__main__":
    raise SystemExit(main())
