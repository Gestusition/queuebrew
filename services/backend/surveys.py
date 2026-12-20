"""Staff usability surveys, with admin reporting limited to round aggregates."""

from datetime import date
from typing import Annotated, Literal

import clock
import datamode
from auth import limit_admin_write, require_admin, require_staff
from cafeteria import get_profile, minutes_of
from database import connection, utc_now
from fastapi import APIRouter, Depends, Header, HTTPException, Path
from observations import limit_heavy_read
from payments import limit_staff_write
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

router = APIRouter()
Answer = Annotated[int, Field(ge=1, le=5, strict=True)]
RoundStatus = Literal["upcoming", "open", "closed"]


class RoundDates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    startDate: str
    endDate: str

    @field_validator("startDate", "endDate")
    @classmethod
    def calendar_date(cls, value: str) -> str:
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
        raise ValueError("Use a valid date in YYYY-MM-DD format")

    @model_validator(mode="after")
    def ordered(self):
        if self.startDate > self.endDate:
            raise ValueError("End date must be on or after the start date")
        return self


class ResponseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    answers: list[Answer] = Field(min_length=10, max_length=10)


class RoundSummary(RoundDates):
    id: int
    status: RoundStatus
    responseCount: int
    aggregateScore: float | None


class RoundList(BaseModel):
    mode: datamode.Mode
    rounds: list[RoundSummary]


class StaffRound(RoundDates):
    id: int
    hasResponded: bool


class Availability(BaseModel):
    mode: datamode.Mode
    serviceDate: str
    insideServiceHours: bool
    available: bool
    round: StaffRound | None


def round_status(start: str, end: str, today: str) -> RoundStatus:
    if today < start:
        return "upcoming"
    return "closed" if today > end else "open"


def survey_day(mode: datamode.Mode) -> tuple[str, bool]:
    profile = get_profile()
    local = clock.now(mode=mode).astimezone(profile.zone)
    minute = local.hour * 60 + local.minute
    return (
        local.date().isoformat(),
        minutes_of(profile.openTime) <= minute < minutes_of(profile.closeTime),
    )


@router.get("/api/admin/sus/rounds", dependencies=[Depends(limit_heavy_read)])
def list_rounds(_: dict = Depends(require_admin)) -> RoundList:
    mode = datamode.current_mode()
    today, _ = survey_day(mode)
    # Start from the round so a cohort with no responses has count 0 and no score.
    with connection() as db:
        rows = db.execute(
            """SELECT r.id, r.start_date, r.end_date, COUNT(s.round_id) AS response_count,
                      2.5 * AVG(
                        (s.answer_1 - 1) + (5 - s.answer_2) +
                        (s.answer_3 - 1) + (5 - s.answer_4) +
                        (s.answer_5 - 1) + (5 - s.answer_6) +
                        (s.answer_7 - 1) + (5 - s.answer_8) +
                        (s.answer_9 - 1) + (5 - s.answer_10)
                      ) AS aggregate_score
               FROM sus_rounds r
               LEFT JOIN sus_responses s ON s.round_id = r.id
               WHERE r.mode = ?
               GROUP BY r.id
               ORDER BY r.start_date DESC, r.id DESC""",
            (mode,),
        ).fetchall()
    return RoundList(
        mode=mode,
        rounds=[
            RoundSummary(
                id=row["id"],
                startDate=row["start_date"],
                endDate=row["end_date"],
                status=round_status(row["start_date"], row["end_date"], today),
                responseCount=row["response_count"],
                aggregateScore=row["aggregate_score"],
            )
            for row in rows
        ],
    )


@router.post("/api/admin/sus/rounds", status_code=201, dependencies=[Depends(limit_admin_write)])
def create_round(
    payload: RoundDates,
    admin: dict = Depends(require_admin),
    expected_mode: Annotated[datamode.Mode | None, Header(alias="X-QueueBrew-Expected-Mode")] = None,
) -> RoundSummary:
    mode = datamode.current_mode()
    if expected_mode is not None and expected_mode != mode:
        raise HTTPException(status_code=409, detail="Survey mode changed. Reload and try again.")
    today, _ = survey_day(mode)
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        overlap = db.execute(
            "SELECT 1 FROM sus_rounds WHERE mode = ? AND start_date <= ? AND end_date >= ? LIMIT 1",
            (mode, payload.endDate, payload.startDate),
        ).fetchone()
        if overlap:
            raise HTTPException(status_code=409, detail="Survey rounds cannot overlap")
        result = db.execute(
            "INSERT INTO sus_rounds (mode, start_date, end_date, created_at, created_by) VALUES (?, ?, ?, ?, ?)",
            (mode, payload.startDate, payload.endDate, utc_now(), admin["email"]),
        )
    return RoundSummary(
        id=result.lastrowid,
        startDate=payload.startDate,
        endDate=payload.endDate,
        status=round_status(payload.startDate, payload.endDate, today),
        responseCount=0,
        aggregateScore=None,
    )


@router.get("/api/sus/availability", dependencies=[Depends(limit_heavy_read)])
def availability(user: dict = Depends(require_staff)) -> Availability:
    mode = datamode.current_mode()
    today, inside_service = survey_day(mode)
    with connection() as db:
        row = db.execute(
            """SELECT r.id, r.start_date, r.end_date, s.round_id IS NOT NULL AS has_responded
               FROM sus_rounds r
               LEFT JOIN sus_responses s ON s.round_id = r.id AND s.user_email = ?
               WHERE r.mode = ? AND r.start_date <= ? AND r.end_date >= ?""",
            (user["email"], mode, today, today),
        ).fetchone()
    current = (
        StaffRound(
            id=row["id"], startDate=row["start_date"], endDate=row["end_date"], hasResponded=bool(row["has_responded"])
        )
        if row
        else None
    )
    return Availability(
        mode=mode,
        serviceDate=today,
        insideServiceHours=inside_service,
        available=current is not None and not current.hasResponded and not inside_service,
        round=current,
    )


@router.post("/api/sus/rounds/{roundId}/response", status_code=201, dependencies=[Depends(limit_staff_write)])
def submit_response(
    payload: ResponseInput,
    roundId: Annotated[int, Path(ge=1, le=2**63 - 1)],
    user: dict = Depends(require_staff),
) -> dict[str, bool]:
    mode = datamode.current_mode()
    today, inside_service = survey_day(mode)
    email = user["email"]
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT r.start_date, r.end_date, s.round_id IS NOT NULL AS has_responded
               FROM sus_rounds r
               LEFT JOIN sus_responses s ON s.round_id = r.id AND s.user_email = ?
               WHERE r.id = ? AND r.mode = ?""",
            (email, roundId, mode),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Survey round not found")
        if row["has_responded"]:
            raise HTTPException(status_code=409, detail="Survey response already submitted")
        if round_status(row["start_date"], row["end_date"], today) != "open":
            raise HTTPException(status_code=409, detail="Survey round is not open")
        if inside_service:
            raise HTTPException(status_code=409, detail="Survey is unavailable during service hours")
        db.execute(
            """INSERT INTO sus_responses
                 (round_id, user_email, answer_1, answer_2, answer_3, answer_4, answer_5,
                  answer_6, answer_7, answer_8, answer_9, answer_10, submitted_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (roundId, email, *payload.answers, utc_now()),
        )
    return {"submitted": True}
