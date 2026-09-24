from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator

from config import checked_ticket_id, require_key
from database import as_utc, connection, utc_now
from notifications import notify_ticket_turn

router = APIRouter()


def staff_guard(request: Request) -> None:
    require_key(request, "staff")


class TicketInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    menuCategory: str = ""

    @field_validator("menuCategory")
    @classmethod
    def valid_menu(cls, value: str) -> str:
        if value not in ("", "standard", "special"):
            raise ValueError("Menu category must be standard or special")
        return value


def ticket_payload(row, waiting_ahead: int = 0) -> dict:
    return {
        "id": row["id"],
        "number": int(row["number"]),
        "status": row["status"],
        "createdAt": as_utc(row["created_at"]),
        "calledAt": as_utc(row["called_at"]),
        "completedAt": as_utc(row["completed_at"]),
        "waitingAhead": waiting_ahead,
    }


@router.post("/api/tickets")
def create_ticket(payload: TicketInput | None = Body(default=None)):
    details = payload or TicketInput()
    with connection() as db:
        latest = db.execute(
            """SELECT occupancy FROM observations WHERE source <> 'demo'
               ORDER BY recorded_at DESC, id DESC LIMIT 1"""
        ).fetchone()
        queue = int(latest[0]) if latest else 0
        ticket_id = str(uuid4())
        created_at = utc_now()
        row = db.execute(
            """INSERT INTO tickets
               (id, created_at, status, queue_at_arrival, menu_category)
               VALUES (?, ?, 'waiting', ?, ?)
               RETURNING id, number, status, created_at, called_at, completed_at""",
            (ticket_id, created_at, queue, details.menuCategory or None),
        ).fetchone()
        waiting_ahead = db.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = 'waiting' AND created_at < ?",
            (created_at,),
        ).fetchone()[0]
    return JSONResponse(ticket_payload(row, waiting_ahead), status_code=201)


@router.get("/api/tickets/queue", dependencies=[Depends(staff_guard)])
def list_tickets():
    with connection() as db:
        rows = db.execute(
            """SELECT id, number, status, created_at, called_at, completed_at
               FROM tickets WHERE status IN ('waiting', 'called')
               ORDER BY created_at, number LIMIT 50"""
        ).fetchall()
    return {"tickets": [ticket_payload(row) for row in rows]}


@router.post("/api/tickets/next", dependencies=[Depends(staff_guard)])
def call_next(background_tasks: BackgroundTasks):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        next_ticket = db.execute(
            """SELECT id FROM tickets WHERE status = 'waiting'
               ORDER BY created_at, number LIMIT 1"""
        ).fetchone()
        if next_ticket is None:
            raise HTTPException(status_code=404, detail="No waiting tickets")
        row = db.execute(
            """UPDATE tickets SET status = 'called', called_at = ?
               WHERE id = ? RETURNING id, number, status, created_at, called_at, completed_at""",
            (utc_now(), next_ticket["id"]),
        ).fetchone()
    background_tasks.add_task(notify_ticket_turn, row["id"], row["number"])
    return ticket_payload(row)


@router.get("/api/tickets/{ticket_id}")
def get_ticket(ticket_id: str):
    ticket_id = checked_ticket_id(ticket_id)
    with connection() as db:
        row = db.execute(
            """SELECT id, number, status, created_at, called_at, completed_at
               FROM tickets WHERE id = ?""",
            (str(ticket_id),),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Ticket not found")
        waiting_ahead = 0
        if row["status"] == "waiting":
            waiting_ahead = db.execute(
                "SELECT COUNT(*) FROM tickets WHERE status = 'waiting' AND created_at < ?",
                (row["created_at"],),
            ).fetchone()[0]
    return ticket_payload(row, waiting_ahead)


@router.post("/api/tickets/{ticket_id}/cancel")
def cancel_ticket(ticket_id: str):
    ticket_id = checked_ticket_id(ticket_id)
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """UPDATE tickets SET status = 'cancelled'
               WHERE id = ? AND status = 'waiting'
               RETURNING id, number, status, created_at, called_at, completed_at""",
            (str(ticket_id),),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=409, detail="Only waiting tickets can be cancelled")
        db.execute(
            "DELETE FROM push_subscriptions WHERE ticket_id = ?", (str(ticket_id),)
        )
    return ticket_payload(row)


@router.post("/api/tickets/{ticket_id}/complete", dependencies=[Depends(staff_guard)])
def complete_ticket(ticket_id: str):
    ticket_id = checked_ticket_id(ticket_id)
    with connection() as db:
        row = db.execute(
            """UPDATE tickets SET status = 'completed', completed_at = ?
               WHERE id = ? AND status = 'called'
               RETURNING id, number, status, created_at, called_at, completed_at""",
            (utc_now(), str(ticket_id)),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=409, detail="Ticket is not called")
    return ticket_payload(row)
