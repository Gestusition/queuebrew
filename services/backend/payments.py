"""Register payments and the waits measured from them.

Staff press "Payment done" once for each customer or group that pays at the register, and the
virtual circuit posts the same events in simulation mode. Payments are matched first in, first
out to the door entries of the same local day: each paying person consumes the earliest entry
not yet served, so the time from that entry to the payment is one measured wait. The wait model
does not train on these; they check its estimates (model.field_check).
"""

from collections import defaultdict
from datetime import date, datetime, timedelta, tzinfo
from uuid import UUID

import clock
import datamode
import simulation
from auth import require_sensor, require_staff, require_user
from config import MAX_PARTY_SIZE
from database import as_utc, connection
from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from ratelimit import STAFF_WRITE, by_user
from shifts import day_start

router = APIRouter()
limit_staff_write = by_user(STAFF_WRITE, require_user)
UNDO_WINDOW = timedelta(minutes=2)
MAX_WAIT_MINUTES = 180.0
IDLE_GAP = timedelta(minutes=3)
# Entries this long before the day's first press are not matched to it.
FIRST_PRESS_WINDOW = timedelta(minutes=15)
MAX_SIMULATION_BATCH = 10000


class PaymentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    partySize: int = Field(default=1, ge=1, le=MAX_PARTY_SIZE, strict=True)
    eventId: UUID | None = None


class SimulatedPayment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paidAt: datetime
    partySize: int = Field(default=1, ge=1, le=MAX_PARTY_SIZE, strict=True)

    @field_validator("paidAt")
    @classmethod
    def within_simulated_day(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("paidAt needs a time zone")
        now = clock.now()
        if not now - timedelta(days=1) <= value <= now + timedelta(minutes=1):
            raise ValueError("paidAt is outside the simulated day")
        return value


class SimulatedPayments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    eventId: UUID
    payments: list[SimulatedPayment] = Field(min_length=1, max_length=MAX_SIMULATION_BATCH)


def _latest_own_payment(db, email: str, mode: str):
    return db.execute(
        """SELECT id, paid_at, party_size, created_at FROM payments
           WHERE recorded_by = ? AND mode = ? ORDER BY id DESC LIMIT 1""",
        (email, mode),
    ).fetchone()


def _undoable(row) -> bool:
    return row is not None and datetime.fromisoformat(row["created_at"]) >= clock.real_now() - UNDO_WINDOW


def payment_payload(row) -> dict:
    return {"id": int(row["id"]), "paidAt": as_utc(row["paid_at"]), "partySize": int(row["party_size"])}


@router.post("/api/payments", dependencies=[Depends(limit_staff_write)])
def record_payment(payload: PaymentInput | None = Body(default=None), user: dict = Depends(require_staff)):
    details = payload or PaymentInput()
    mode = datamode.current_mode()
    # The register keeps wall time live; in simulation it follows the virtual clock like the circuit.
    paid_at = clock.now() if mode == "simulation" else clock.real_now()
    with connection() as db:
        row = db.execute(
            """INSERT INTO payments (paid_at, party_size, mode, recorded_by, created_at, event_id)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING
               RETURNING id, paid_at, party_size""",
            (
                clock.iso(paid_at),
                details.partySize,
                mode,
                user["email"],
                clock.iso(clock.real_now()),
                str(details.eventId) if details.eventId else None,
            ),
        ).fetchone()
    if row is None:
        return JSONResponse({"duplicate": True}, status_code=200)
    return JSONResponse(payment_payload(row), status_code=201)


@router.post("/api/payments/undo", dependencies=[Depends(limit_staff_write)])
def undo_payment(user: dict = Depends(require_staff)):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = _latest_own_payment(db, user["email"], datamode.current_mode())
        if not _undoable(row):
            raise HTTPException(status_code=409, detail="No recent payment to undo")
        db.execute("DELETE FROM payments WHERE id = ?", (row["id"],))
    return payment_payload(row)


@router.get("/api/payments/today")
def payments_today(user: dict = Depends(require_staff)):
    # Imported here: model imports this module for matched_waits.
    from model import current_estimate

    mode = datamode.current_mode()
    now = clock.now()
    estimate = current_estimate(now)
    with connection() as db:
        summary = db.execute(
            """SELECT COUNT(*) AS payments, COALESCE(SUM(party_size), 0) AS people, MAX(paid_at) AS last_paid
               FROM payments WHERE mode = ? AND paid_at >= ?""",
            (mode, clock.iso(day_start(now))),
        ).fetchone()
        latest = _latest_own_payment(db, user["email"], mode)
    return {
        "payments": int(summary["payments"]),
        "peopleServed": int(summary["people"]),
        "lastPaymentAt": as_utc(summary["last_paid"]),
        **{
            key: estimate[key]
            for key in ("waitMinutes", "throughMinutes", "waitAlertMinutes", "longWait", "plan", "actions")
        },
        "undoAvailable": _undoable(latest),
        "maxPartySize": MAX_PARTY_SIZE,
        "mode": mode,
    }


@router.post(
    "/api/simulation/payments",
    dependencies=[Depends(require_sensor), Depends(simulation.require_enabled)],
)
def add_simulated_payments(batch: SimulatedPayments):
    # Not rate limited: the virtual circuit posts one batch per poll however fast the clock runs.
    created_at = clock.iso(clock.real_now())
    inserted = 0
    with connection() as db:
        for index, item in enumerate(batch.payments):
            cursor = db.execute(
                """INSERT INTO payments (paid_at, party_size, mode, recorded_by, created_at, event_id)
                   VALUES (?, ?, 'simulation', NULL, ?, ?)
                   ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING""",
                (clock.iso(item.paidAt), item.partySize, created_at, f"{batch.eventId}:{index}"),
            )
            inserted += cursor.rowcount
    if inserted == 0:
        return JSONResponse({"duplicate": True}, status_code=200)
    return JSONResponse({"inserted": inserted}, status_code=201)


def matched_waits(
    db, mode: str, zone: tzinfo, since: str | None = None
) -> list[tuple[date, list[datetime], list[tuple[int, float]], list[datetime]]]:
    """Payments matched first in, first out to the door entries of their local day.

    Returns one `(day, entries, matches, paid)` per day with payments: `entries` are that day's
    door entries (one per person, in order) up to its last payment, each match is
    `(entry index, minutes from entry to payment)`, and `paid` has one time per paying person.
    Each payment consumes `party_size` entries. When the register has been idle for
    `IDLE_GAP_MINUTES`, anyone who entered before the previous payment and is still unmatched is
    skipped: they did not queue, or their press was missed, and would shift every later match.
    The day's first press likewise skips anyone who entered more than `FIRST_PRESS_WINDOW` before it.
    """
    payments = db.execute(
        """SELECT paid_at, party_size FROM payments
           WHERE mode = ? AND (? IS NULL OR paid_at >= ?)
           ORDER BY paid_at, id""",
        (mode, since, since),
    ).fetchall()
    if not payments:
        return []
    first = datetime.fromisoformat(payments[0]["paid_at"]).astimezone(zone)
    observations = db.execute(
        """SELECT recorded_at, arrivals FROM observations
           WHERE source = ? AND arrivals > 0 AND recorded_at >= ? AND recorded_at <= ?
           ORDER BY recorded_at, id""",
        (
            datamode.SOURCES[mode],
            clock.iso(first.replace(hour=0, minute=0, second=0, microsecond=0)),
            payments[-1]["paid_at"],
        ),
    ).fetchall()

    entries: dict[date, list[datetime]] = defaultdict(list)
    for row in observations:
        moment = datetime.fromisoformat(row["recorded_at"])
        entries[moment.astimezone(zone).date()].extend([moment] * int(row["arrivals"]))
    by_day: dict[date, list[tuple[datetime, int]]] = defaultdict(list)
    for row in payments:
        moment = datetime.fromisoformat(row["paid_at"])
        by_day[moment.astimezone(zone).date()].append((moment, int(row["party_size"])))

    result = []
    for day, day_payments in sorted(by_day.items()):
        line = entries.get(day, [])
        matches: list[tuple[int, float]] = []
        served = 0
        previous = None
        for paid_at, party_size in day_payments:
            if previous is not None and paid_at - previous >= IDLE_GAP:
                while served < len(line) and line[served] <= previous:
                    served += 1
            elif previous is None:
                # Presses may start late in the service: people who entered long before the first
                # press paid unrecorded and would shift every later match.
                while served < len(line) and paid_at - line[served] > FIRST_PRESS_WINDOW:
                    served += 1
            previous = paid_at
            for index in range(served, min(served + party_size, len(line))):
                minutes = (paid_at - line[index]).total_seconds() / 60
                if 0 <= minutes <= MAX_WAIT_MINUTES:
                    matches.append((index, minutes))
            served = min(served + party_size, len(line))
        paid = [moment for moment, party_size in day_payments for _ in range(party_size)]
        result.append((day, line, matches, paid))
    return result
