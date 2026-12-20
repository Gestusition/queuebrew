"""Coverage spans bracketed by healthy heartbeats from the physical doorway counter."""

from datetime import datetime, timedelta
from sqlite3 import Connection
from uuid import UUID

import clock
from auth import require_sensor
from database import connection
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

router = APIRouter()
MAX_HEARTBEAT_GAP = timedelta(seconds=10)


class CounterHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    streamId: UUID


def record_heartbeat(db: Connection, stream_id: UUID, now: datetime) -> None:
    stream = str(stream_id)
    at = clock.iso(now)
    last = db.execute("SELECT id, stream_id, through_at FROM counter_coverage ORDER BY id DESC LIMIT 1").fetchone()
    if last and last["stream_id"] == stream:
        through = datetime.fromisoformat(last["through_at"])
        if now <= through:
            return
        if now - through <= MAX_HEARTBEAT_GAP:
            db.execute("UPDATE counter_coverage SET through_at = ? WHERE id = ?", (at, last["id"]))
            return
    db.execute("INSERT INTO counter_coverage (stream_id, start_at, through_at) VALUES (?, ?, ?)", (stream, at, at))


def covers(db: Connection, start: datetime, end: datetime) -> bool:
    return (
        db.execute(
            """SELECT 1 FROM counter_coverage WHERE start_at <= ? AND through_at >= ? LIMIT 1""",
            (clock.iso(start), clock.iso(end)),
        ).fetchone()
        is not None
    )


@router.post("/api/observations/heartbeat", dependencies=[Depends(require_sensor)])
def heartbeat(payload: CounterHeartbeat):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        record_heartbeat(db, payload.streamId, clock.real_now())
    return {"recorded": True}
