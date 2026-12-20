import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

DATABASE_PATH = Path(os.getenv("SQLITE_PATH", "/data/queuebrew.sqlite3"))
MIGRATIONS_PATH = Path(__file__).parent / "migrations"


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def as_utc(value: str | None) -> str | None:
    if value is None:
        return None
    return datetime.fromisoformat(value).astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def open_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH, timeout=10, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


@contextmanager
def connection():
    db = open_connection()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_migration_history(db: sqlite3.Connection, migrations: list[Path]) -> set[str]:
    """Reject incompatible or partially applied histories before running any SQL migration."""
    has_history = db.execute(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    applied = {row[0] for row in db.execute("SELECT version FROM schema_migrations")} if has_history else set()
    expected = {path.name for path in migrations[: len(applied)]}
    shifts = {row["name"] for row in db.execute("PRAGMA table_info(shift_plans)")}
    observations = {row["name"] for row in db.execute("PRAGMA table_info(observations)")}
    wait_model_applied = "007_entry_wait_model.sql" in applied
    availability_columns = {"captured_at", "available_at", "simulation_epoch"}
    availability_applied = "016_observation_availability.sql" in applied
    occupancy_applied = "018_occupancy_history.sql" in applied
    if (
        applied != expected
        or "plan_json" in shifts
        or ("plan" in shifts) != wait_model_applied
        or ("001_schema.sql" in applied and ("occupancy" in observations) == wait_model_applied)
        or (availability_columns & observations) != (availability_columns if availability_applied else set())
        or ("counter_stream_id" in observations) != occupancy_applied
    ):
        raise RuntimeError(
            "Incompatible SQLite migration history or schema. Use the matching checkout or a canonical database. "
            "See docs/integration-compatibility.md."
        )
    return applied


def initialize_database() -> None:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    migrations = sorted(MIGRATIONS_PATH.glob("[0-9][0-9][0-9]_*.sql"))
    if len({path.name[:3] for path in migrations}) != len(migrations):
        raise RuntimeError("Duplicate SQLite migration numbers. See docs/integration-compatibility.md.")
    with connection() as db:
        applied = check_migration_history(db, migrations)
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        for path in migrations:
            if path.name in applied:
                continue
            db.executescript(path.read_text(encoding="utf-8"))
            db.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (path.name, utc_now()),
            )
