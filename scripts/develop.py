"""Run Docker development services and the host USB bridge together."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from threading import Event, Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hardware" / "bridge"))
from dev import stop_process, watch_bridge

COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.dev.yaml"]


def main() -> int:
    if importlib.util.find_spec("serial") is None:
        print("Install the bridge dependency first: python -m pip install -r hardware/bridge/requirements.txt", flush=True)
        return 1
    stop = Event()
    bridge = Thread(target=watch_bridge, args=(ROOT / "hardware" / "bridge" / "bridge.py", stop))
    compose = subprocess.Popen(COMPOSE + ["up", "--build", "--watch", "--force-recreate", "--remove-orphans"], cwd=ROOT)
    bridge.start()
    try:
        return compose.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        bridge.join(timeout=5)
        stop_process(compose)
        subprocess.run(COMPOSE + ["down", "--remove-orphans"], cwd=ROOT, check=False)


if __name__ == "__main__":
    raise SystemExit(main())
