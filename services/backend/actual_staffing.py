"""Actual staffing observations and their overlay on the planned schedule."""

from datetime import date
from sqlite3 import Connection, Row

from database import as_utc


def stored_changes(db: Connection, mode: str, day: date) -> list[Row]:
    return db.execute(
        """SELECT start_time, close_time, serving, payment, recorded_at FROM actual_shift_changes
           WHERE service_date = ? AND mode = ?
           ORDER BY start_time, observed_at, recorded_at, id""",
        (day.isoformat(), mode),
    ).fetchall()


def intervals(changes: list[Row]) -> list[dict]:
    """Carry observed counts through the next change or the closing time recorded with them."""
    rows = []
    for index, change in enumerate(changes):
        start, end = change["start_time"], change["close_time"]
        if index + 1 < len(changes):
            end = min(end, changes[index + 1]["start_time"])
        if start < end:
            for station in ("serving", "payment"):
                rows.append({"station": station, "start": start, "end": end, "staff": change[station]})
    return sorted(rows, key=lambda row: (row["station"] != "serving", row["start"]))


def actual_plan(db: Connection, mode: str, day: date) -> dict | None:
    changes = stored_changes(db, mode, day)
    if not changes:
        return None
    confirmation = db.execute(
        """SELECT confirmed_at, confirmed_by FROM actual_shift_confirmations
           WHERE service_date = ? AND mode = ?""",
        (day.isoformat(), mode),
    ).fetchone()
    return {
        "rows": intervals(changes),
        "updatedAt": as_utc(max(row["recorded_at"] for row in changes)),
        "confirmedAt": as_utc(confirmation["confirmed_at"]) if confirmation else None,
        "confirmedBy": confirmation["confirmed_by"] if confirmation else None,
    }


def overlay(planned: list[dict], actual: list[dict]) -> list[dict]:
    """Preserve planned intervals only where instructions from an actual change do not apply."""
    remaining = []
    for row in planned:
        start, end = row["start"], row["end"]
        for override in actual:
            if override["station"] != row["station"] or override["end"] <= start or override["start"] >= end:
                continue
            if start < override["start"]:
                remaining.append({**row, "start": start, "end": override["start"]})
            start = override["end"]
            if start >= end:
                break
        if start < end:
            remaining.append({**row, "start": start})
    return sorted([*remaining, *actual], key=lambda row: (row["station"] != "serving", row["start"]))
