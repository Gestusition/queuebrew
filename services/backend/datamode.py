"""Active data mode: live sensor data or the simulation, switched at runtime by admins.

Both modes share one SQLite database. Observations carry their source ('sensor' or
'simulation') and payments carry their mode, and every read filters on the active mode,
so simulated records never appear in live history, forecasts, or staffing.
"""

from threading import Lock
from typing import Literal

from config import DATA_MODE
from database import connection, utc_now

Mode = Literal["live", "simulation"]
SOURCES: dict[str, str] = {"live": "sensor", "simulation": "simulation"}

_lock = Lock()
_mode: str | None = None


def current_mode() -> Mode:
    global _mode
    with _lock:
        if _mode is not None:
            return _mode  # type: ignore[return-value]
    with connection() as db:
        row = db.execute("SELECT value FROM settings WHERE key = 'mode'").fetchone()
    mode = row["value"] if row and row["value"] in SOURCES else DATA_MODE
    with _lock:
        _mode = mode
    return mode  # type: ignore[return-value]


def set_mode(mode: Mode, updated_by: str | None) -> None:
    global _mode
    with connection() as db:
        db.execute(
            """INSERT INTO settings(key, value, updated_at, updated_by) VALUES ('mode', ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                 updated_at = excluded.updated_at, updated_by = excluded.updated_by""",
            (mode, utc_now(), updated_by),
        )
    with _lock:
        _mode = mode


def is_simulation() -> bool:
    return current_mode() == "simulation"


def observation_source() -> str:
    return SOURCES[current_mode()]
