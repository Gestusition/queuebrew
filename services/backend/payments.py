"""Register payments and the waits measured from them.

Staff press "Payment done" once for each customer or group that pays at the register, and the
virtual circuit posts the same events in simulation mode. Payments are matched first in, first
out to the entrance counts of the same local day: each paying person consumes the earliest
arrival not yet served, so the time from that arrival to the payment is one measured wait.
"""

from collections import defaultdict, deque
from datetime import datetime, timedelta, tzinfo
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

router = APIRouter()
limit_staff_write = by_user(STAFF_WRITE, require_user)
UNDO_WINDOW = timedelta(minutes=2)
MAX_WAIT_MINUTES = 180.0
MAX_SERVICE_SECONDS = 3600.0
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
    # Imported here: observations imports model, which imports this module.
    from observations import current_occupancy, local_day_start

    mode = datamode.current_mode()
    now = clock.now()
    with connection() as db:
        summary = db.execute(
            """SELECT COUNT(*) AS payments, COALESCE(SUM(party_size), 0) AS people, MAX(paid_at) AS last_paid
               FROM payments WHERE mode = ? AND paid_at >= ?""",
            (mode, local_day_start(now)),
        ).fetchone()
        occupancy = current_occupancy(db, now)
        latest = _latest_own_payment(db, user["email"], mode)
    return {
        "payments": int(summary["payments"]),
        "peopleServed": int(summary["people"]),
        "lastPaymentAt": as_utc(summary["last_paid"]),
        "occupancy": occupancy,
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


def measured_waits(
    db, mode: str, zone: tzinfo, since: str | None = None
) -> tuple[list[tuple[datetime, int, float]], list[float]]:
    """Waits and service times derived from payments matched FIFO to entrance arrivals.

    Returns `(waits, service_seconds)`. Each wait is `(arrived_at, queue_at_arrival, minutes)`:
    a row with `arrivals=k` gives k arrivals at its `recorded_at`, and the queue at arrival is the
    occupancy before that row. Each payment consumes `party_size` arrivals in order. Counts restart
    each local day, and a day stops matching once its arrivals run out. Service seconds per
    customer come from the gap to the previous payment, divided by the party size, but only when
    the payer arrived before that previous payment, so the register was busy the whole time.
    """
    payments = db.execute(
        """SELECT paid_at, party_size FROM payments
           WHERE mode = ? AND (? IS NULL OR paid_at >= ?)
           ORDER BY paid_at, id""",
        (mode, since, since),
    ).fetchall()
    if not payments:
        return [], []
    first = datetime.fromisoformat(payments[0]["paid_at"]).astimezone(zone)
    first_day = clock.iso(first.replace(hour=0, minute=0, second=0, microsecond=0))
    observations = db.execute(
        """SELECT recorded_at, arrivals, occupancy FROM observations
           WHERE source = ? AND recorded_at >= ? AND recorded_at <= ?
           ORDER BY recorded_at, id""",
        (datamode.SOURCES[mode], first_day, payments[-1]["paid_at"]),
    ).fetchall()

    arrivals: dict = defaultdict(deque)
    previous_occupancy: dict = defaultdict(int)
    for row in observations:
        moment = datetime.fromisoformat(row["recorded_at"])
        day = moment.astimezone(zone).date()
        arrivals[day].extend([(moment, previous_occupancy[day])] * int(row["arrivals"]))
        previous_occupancy[day] = int(row["occupancy"])

    by_day: dict = defaultdict(list)
    for row in payments:
        moment = datetime.fromisoformat(row["paid_at"])
        by_day[moment.astimezone(zone).date()].append((moment, int(row["party_size"])))

    waits: list[tuple[datetime, int, float]] = []
    service: list[float] = []
    for day, day_payments in sorted(by_day.items()):
        line = arrivals.get(day, deque())
        previous_paid = None
        for paid_at, party_size in day_payments:
            first_arrival = None
            for _ in range(min(party_size, len(line))):
                arrived_at, queue = line.popleft()
                first_arrival = first_arrival or arrived_at
                minutes = (paid_at - arrived_at).total_seconds() / 60
                if 0 <= minutes <= MAX_WAIT_MINUTES:
                    waits.append((arrived_at, queue, minutes))
            if first_arrival is None:
                break  # Arrivals ran out: the entrance sensor missed people or payments ran ahead.
            if previous_paid is not None and first_arrival <= previous_paid:
                seconds = (paid_at - previous_paid).total_seconds() / party_size
                if 0 < seconds <= MAX_SERVICE_SECONDS:
                    service.append(seconds)
            previous_paid = paid_at
    return waits, service
