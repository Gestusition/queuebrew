"""Application clock. Live mode uses wall time; simulation mode replaces it with the virtual clock."""

from datetime import UTC, datetime

from config import DATA_MODE


def now() -> datetime:
    if DATA_MODE == "simulation":
        import simulation

        return simulation.now()
    return datetime.now(UTC)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def now_iso() -> str:
    return iso(now())
