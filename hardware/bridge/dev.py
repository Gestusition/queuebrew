"""Restart the serial bridge when its Python source changes during development."""

import subprocess
import sys
import time
from pathlib import Path
from threading import Event

RESTART_DELAY_SECONDS = 3


def source_versions(directory: Path) -> dict[Path, tuple[int, int]]:
    versions = {}
    for path in directory.rglob("*.py"):
        if any(part in (".venv", "__pycache__") for part in path.relative_to(directory).parts):
            continue
        try:
            details = path.stat()
        except FileNotFoundError:
            continue
        versions[path] = (details.st_mtime_ns, details.st_size)
    return versions


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def watch_bridge(entrypoint: Path, stop: Event | None = None, args: list[str] | None = None) -> None:
    stop = stop or Event()
    command = [sys.executable, "-u", str(entrypoint), *(args or [])]
    versions = source_versions(entrypoint.parent)
    process = subprocess.Popen(command)
    crashed_at = None
    try:
        while not stop.wait(0.25):
            if process.poll() not in (None, 0):
                # Restart a crashed bridge after a short pause instead of leaving it down.
                crashed_at = crashed_at or time.monotonic()
                if time.monotonic() - crashed_at >= RESTART_DELAY_SECONDS:
                    print("Bridge stopped unexpectedly; restarting.", flush=True)
                    process = subprocess.Popen(command)
                    crashed_at = None
                continue
            updated = source_versions(entrypoint.parent)
            if updated == versions:
                continue
            # Let an editor finish an atomic save before reopening the serial port.
            if stop.wait(0.15):
                break
            versions = source_versions(entrypoint.parent)
            stop_process(process)
            print("Bridge source changed; restarting.", flush=True)
            process = subprocess.Popen(command)
    finally:
        stop_process(process)


if __name__ == "__main__":
    try:
        watch_bridge(Path(__file__).with_name("bridge.py"), args=sys.argv[1:])
    except KeyboardInterrupt:
        pass
