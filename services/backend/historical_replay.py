"""Anonymous arrival cohorts with event-time and availability cutoffs."""

import csv
import io
from datetime import date, datetime, time, timedelta
from sqlite3 import Connection
from typing import Annotated

import clock
import datamode
import simulation
from auth import require_admin
from cafeteria import get_profile, minutes_of
from database import connection
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from observations import limit_heavy_read

router = APIRouter()
REPLAY_CLOCK = r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"
MAX_REPLAY_ARRIVALS = 10_000


def replay_clock(mode: datamode.Mode) -> tuple[datetime, int | None]:
    return simulation.clock_and_epoch() if mode == "simulation" else (clock.real_now(), None)


def selected_range(day: date, as_of: str | None, zone, now: datetime) -> tuple[datetime, datetime]:
    if day in {date.min, date.max}:
        raise HTTPException(400, "Choose a date with valid day boundaries")
    start = datetime.combine(day, time.min, zone)
    end = start + (timedelta(minutes=minutes_of(as_of)) if as_of else timedelta(days=1, microseconds=-1))
    return start, min(now, end)


def historical_rows(
    db: Connection,
    mode: datamode.Mode,
    start: datetime,
    cutoff: datetime,
    active_epoch: int | None,
) -> list:
    if cutoff < start:
        return []
    start_at = clock.iso(start)
    end_at = clock.iso(cutoff)
    if mode == "live":
        return db.execute(
            """SELECT COALESCE(captured_at, recorded_at) AS entry_at, arrivals,
                      COALESCE(available_at, recorded_at) AS available
               FROM observations
               WHERE source = 'sensor' AND arrivals > 0 AND recorded_at >= ?
                     AND COALESCE(captured_at, recorded_at) >= ?
                     AND COALESCE(captured_at, recorded_at) <= ?
                     AND COALESCE(available_at, recorded_at) <= ?
               ORDER BY entry_at, id""",
            (start_at, start_at, end_at, end_at),
        ).fetchall()

    epoch = active_epoch
    if epoch is None:
        end_of_day = clock.iso(start + timedelta(days=1))
        epoch = db.execute(
            """SELECT MAX(simulation_epoch) FROM observations
               WHERE source = 'simulation' AND recorded_at >= ? AND recorded_at < ?""",
            (start_at, end_of_day),
        ).fetchone()[0]
    return db.execute(
        """SELECT recorded_at AS entry_at, arrivals, available_at AS available FROM observations
           WHERE source = 'simulation' AND arrivals > 0 AND simulation_epoch = ?
                 AND recorded_at >= ? AND recorded_at <= ? AND available_at <= ?
           ORDER BY recorded_at, id""",
        (epoch, start_at, end_at, end_at),
    ).fetchall()


def read_historical(day: date, as_of: str | None, mode: datamode.Mode, zone) -> tuple[list, datetime]:
    now, epoch = replay_clock(mode)
    start, cutoff = selected_range(day, as_of, zone, now)
    with connection() as db:
        db.execute("PRAGMA query_only = ON")
        rows = historical_rows(db, mode, start, cutoff, epoch if day == now.astimezone(zone).date() else None)
    return rows, cutoff


def expand_arrivals(rows: list) -> list[datetime]:
    if sum(row["arrivals"] for row in rows) > MAX_REPLAY_ARRIVALS:
        raise HTTPException(400, "Use an earlier cutoff to replay at most 10,000 arrivals")
    return [datetime.fromisoformat(row["entry_at"]) for row in rows for _ in range(row["arrivals"])]


@router.get("/api/admin/entry-history/{service_date}.csv", dependencies=[Depends(limit_heavy_read)])
def arrival_export(
    service_date: date,
    asOf: Annotated[str | None, Query(pattern=REPLAY_CLOCK)] = None,
    _: dict = Depends(require_admin),
):
    mode = datamode.current_mode()
    rows, cutoff = read_historical(service_date, asOf, mode, get_profile().zone)
    content = io.StringIO(newline="")
    writer = csv.writer(content, lineterminator="\r\n")
    writer.writerow(("entry_time", "arrival_count", "available_at"))
    writer.writerows((row["entry_at"], row["arrivals"], row["available"]) for row in rows)
    return Response(
        content.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="queuebrew-{mode}-arrivals-{service_date.isoformat()}.csv"',
            "Cache-Control": "no-store",
            "X-QueueBrew-Replay-Through": clock.iso(cutoff),
        },
    )
