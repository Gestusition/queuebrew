import tempfile
import time
import unittest
from pathlib import Path
from threading import Event, Thread

from dev import watch_bridge


class BridgeReloadTest(unittest.TestCase):
    def test_saved_source_restarts_the_running_bridge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entrypoint = root / "bridge.py"
            output = root / "generation.txt"

            def write_source(generation):
                entrypoint.write_text(
                    f"from pathlib import Path\nimport time\n"
                    f"Path({str(output)!r}).write_text({generation!r})\n"
                    "while True: time.sleep(0.1)\n",
                    encoding="utf-8",
                )

            def wait_for(generation):
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    if output.exists() and output.read_text() == generation:
                        return
                    time.sleep(0.05)
                self.fail(f"Bridge did not run source generation {generation}")

            write_source("first")
            stop = Event()
            watcher = Thread(target=watch_bridge, args=(entrypoint, stop))
            watcher.start()
            try:
                wait_for("first")
                write_source("second")
                wait_for("second")
            finally:
                stop.set()
                watcher.join(timeout=5)
            self.assertFalse(watcher.is_alive(), "Watcher must stop and close its child process")


if __name__ == "__main__":
    unittest.main()
