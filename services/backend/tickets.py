from uuid import uuid4

import datamode
from auth import ROLE_RANK, require_staff, require_user
from cafeteria import get_profile
from config import checked_ticket_id
from database import as_utc, connection, utc_now
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException
from fastapi.responses import JSONResponse
from notifications import notify_ticket_turn
from observations import current_occupancy
from pydantic import BaseModel, ConfigDict, field_validator
from ratelimit import STAFF_WRITE, TICKET_WRITE, by_user

router = APIRouter()
limit_ticket_write = by_user(TICKET_WRITE, require_user)
limit_staff_write = by_user(STAFF_WRITE, require_user)


class TicketInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    menuCategory: str = ""

    @field_validator("menuCategory")
    @classmethod
    def valid_menu(cls, value: str) -> str:
        if value and value not in get_profile().menuCategories:
            raise ValueError("Unknown menu category")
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


TICKET_COLUMNS = "id, number, status, created_at, called_at, completed_at, user_email, mode"


def waiting_ahead_of(db, created_at: str, mode: str | None = None) -> int:
    return db.execute(
        "SELECT COUNT(*) FROM tickets WHERE status = 'waiting' AND mode = ? AND created_at < ?",
        (mode or datamode.current_mode(), created_at),
    ).fetchone()[0]


def visible_ticket(db, ticket_id: str, user: dict):
    row = db.execute(f"SELECT {TICKET_COLUMNS} FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    # Students only see their own tickets; a missing and a foreign ticket look the same.
    if row is None or (ROLE_RANK[user["role"]] < ROLE_RANK["staff"] and row["user_email"] != user["email"]):
        raise HTTPException(status_code=404, detail="Ticket not found")
    return row


@router.post("/api/tickets", dependencies=[Depends(limit_ticket_write)])
def create_ticket(payload: TicketInput | None = Body(default=None), user: dict = Depends(require_user)):
    details = payload or TicketInput()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute(
            f"""SELECT {TICKET_COLUMNS} FROM tickets
                WHERE user_email = ? AND mode = ? AND status IN ('waiting', 'called')
                ORDER BY created_at LIMIT 1""",
            (user["email"], datamode.current_mode()),
        ).fetchone()
        if active is not None:
            ahead = waiting_ahead_of(db, active["created_at"]) if active["status"] == "waiting" else 0
            return JSONResponse(ticket_payload(active, ahead), status_code=200)
        queue = current_occupancy(db)
        ticket_id = str(uuid4())
        created_at = utc_now()
        row = db.execute(
            """INSERT INTO tickets
               (id, created_at, status, queue_at_arrival, menu_category, user_email, mode)
               VALUES (?, ?, 'waiting', ?, ?, ?, ?)
               RETURNING id, number, status, created_at, called_at, completed_at""",
            (ticket_id, created_at, queue, details.menuCategory or None, user["email"], datamode.current_mode()),
        ).fetchone()
        waiting_ahead = waiting_ahead_of(db, created_at)
    return JSONResponse(ticket_payload(row, waiting_ahead), status_code=201)


@router.get("/api/tickets/queue")
def list_tickets(_: dict = Depends(require_staff)):
    with connection() as db:
        rows = db.execute(
            """SELECT id, number, status, created_at, called_at, completed_at
               FROM tickets WHERE status IN ('waiting', 'called') AND mode = ?
               ORDER BY created_at, number LIMIT 50""",
            (datamode.current_mode(),),
        ).fetchall()
    return {"tickets": [ticket_payload(row) for row in rows]}


@router.post("/api/tickets/next", dependencies=[Depends(limit_staff_write)])
def call_next(background_tasks: BackgroundTasks, _: dict = Depends(require_staff)):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        next_ticket = db.execute(
            """SELECT id FROM tickets WHERE status = 'waiting' AND mode = ?
               ORDER BY created_at, number LIMIT 1""",
            (datamode.current_mode(),),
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
def get_ticket(ticket_id: str, user: dict = Depends(require_user)):
    ticket_id = checked_ticket_id(ticket_id)
    with connection() as db:
        row = visible_ticket(db, ticket_id, user)
        waiting_ahead = waiting_ahead_of(db, row["created_at"], row["mode"]) if row["status"] == "waiting" else 0
    return ticket_payload(row, waiting_ahead)


@router.post("/api/tickets/{ticket_id}/cancel", dependencies=[Depends(limit_ticket_write)])
def cancel_ticket(ticket_id: str, user: dict = Depends(require_user)):
    ticket_id = checked_ticket_id(ticket_id)
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        visible_ticket(db, ticket_id, user)
        row = db.execute(
            """UPDATE tickets SET status = 'cancelled'
               WHERE id = ? AND status = 'waiting'
               RETURNING id, number, status, created_at, called_at, completed_at""",
            (str(ticket_id),),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=409, detail="Only waiting tickets can be cancelled")
        db.execute("DELETE FROM push_subscriptions WHERE ticket_id = ?", (str(ticket_id),))
    return ticket_payload(row)


@router.post("/api/tickets/{ticket_id}/complete", dependencies=[Depends(limit_staff_write)])
def complete_ticket(ticket_id: str, _: dict = Depends(require_staff)):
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
