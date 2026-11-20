"""Application clock. Live mode uses wall time; simulation mode replaces it with the virtual clock."""

from datetime import UTC, datetime

import datamode


def real_now() -> datetime:
    return datetime.now(UTC)


def now() -> datetime:
    """Simulated time while simulation mode is on, otherwise wall time."""
    if datamode.is_simulation():
        import simulation  # imported lazily to avoid an import cycle

        return simulation.now()
    return real_now()


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def now_iso() -> str:
    return iso(now())
