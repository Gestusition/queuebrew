"""Analyze anonymous, coverage-confirmed field wait pairs against the bundled IE model."""

import argparse
import csv
import json
import re
import sys
from datetime import date, datetime, timedelta
from math import sqrt
from pathlib import Path
from statistics import fmean

BACKEND = Path(__file__).resolve().parents[1] / "services" / "backend"
sys.path.insert(0, str(BACKEND))

import wait_model
from cafeteria import Profile
from shifts import ShiftPlanInput


def zoned(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() is None:
        raise ValueError("Use timestamps with an explicit UTC offset")
    return timestamp


def records(path: Path, fields: set[str]):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not fields.issubset(reader.fieldnames or ()):
            raise ValueError("CSV is missing required columns")
        yield from reader


def arrival_history(path: Path, day: date, profile: Profile) -> list[tuple[datetime, datetime]]:
    history = []
    for row in records(path, {"entry_time", "arrival_count", "available_at"}):
        entered = zoned(row["entry_time"])
        available = zoned(row["available_at"])
        count = int(row["arrival_count"])
        if available < entered or entered.astimezone(profile.zone).date() != day or not 1 <= count <= 100:
            raise ValueError("Arrival export contains incompatible dates, availability, or counts")
        history.extend([(entered, available)] * count)
        if len(history) > 10_000:
            raise ValueError("Use an arrival export with at most 10,000 entrants")
    return sorted(history)


def local_minute(moment, profile):
    local = moment.astimezone(profile.zone)
    return local.hour * 60 + local.minute + local.second / 60 + local.microsecond / 60_000_000


def evaluate_field(samples, history, day: date, profile: Profile, plan):
    eligible = []
    excluded = []
    seen = set()
    for row in samples:
        identifier = row["sample_id"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", identifier) or identifier in seen:
            raise ValueError("Sample IDs must be unique anonymous codes")
        seen.add(identifier)
        entered, paid = zoned(row["entry_at"]), zoned(row["payment_at"])
        if row["joined_line"] not in {"yes", "no"} or row["coverage_confirmed"] not in {"yes", "no"}:
            raise ValueError("Joined-line and counter-coverage columns require yes or no")
        if paid <= entered or entered.astimezone(profile.zone).date() != day:
            raise ValueError("Sample times must be ordered and belong to the selected service date")
        if row["joined_line"] == "no" or row["coverage_confirmed"] == "no":
            reason = "did not join the line" if row["joined_line"] == "no" else "unconfirmed coverage"
            excluded.append({"sampleId": identifier, "reason": reason})
        else:
            eligible.append((entered, paid, identifier))
    seconds = profile.service_seconds()
    schedule = wait_model.schedule(plan, profile.usual_staff(), seconds)
    used = set()
    results = []
    for entered, paid, identifier in sorted(eligible):
        minute = local_minute(entered, profile)
        if not wait_model.OPEN_MINUTE <= minute < wait_model.CLOSE_MINUTE:
            excluded.append({"sampleId": identifier, "reason": "outside modeled service window"})
            continue
        match = min(
            (
                index
                for index, (crossing, _) in enumerate(history)
                if index not in used and abs(crossing - entered) <= timedelta(seconds=5)
            ),
            key=lambda index: (abs(history[index][0] - entered), index),
            default=None,
        )
        if match is None:
            excluded.append({"sampleId": identifier, "reason": "no unused timed entrance within five seconds"})
            continue
        used.add(match)
        prior = [
            local_minute(crossing, profile)
            for index, (crossing, available) in enumerate(history)
            if index != match and crossing <= entered and available <= entered
        ]
        predicted = float(wait_model.estimates_for_entries([*prior, minute], schedule, seconds)[-1])
        elapsed = (paid - entered).total_seconds() / 60
        adjusted = max(0, elapsed - (sum(seconds) + profile.walkSeconds) / 60)
        results.append(
            {
                "sampleId": identifier,
                "elapsedMinutes": elapsed,
                "adjustedQueueMinutes": adjusted,
                "predictedMinutes": predicted,
                "errorMinutes": predicted - adjusted,
            }
        )
    return results, excluded


def metrics(results):
    errors = [item["errorMinutes"] for item in results]
    return {
        "matched": len(results),
        "maeMinutes": fmean(map(abs, errors)) if errors else None,
        "rmseMinutes": sqrt(fmean(error**2 for error in errors)) if errors else None,
        "biasMinutes": fmean(errors) if errors else None,
        "adjustedShareWithin5Minutes": (
            sum(row["adjustedQueueMinutes"] <= 5 for row in results) / len(results) if results else None
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entries", required=True, type=Path)
    parser.add_argument("--samples", required=True, type=Path)
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path, help="JSON array of QueueBrew shift rows")
    parser.add_argument("--output", required=True, type=Path, help="New JSON report path")
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    try:
        profile = Profile.model_validate_json(args.profile.read_text(encoding="utf-8"))
        planned = ShiftPlanInput(date=args.date, rows=json.loads(args.plan.read_text(encoding="utf-8")))
        history = arrival_history(args.entries, args.date, profile)
        samples = records(args.samples, {"sample_id", "entry_at", "payment_at", "joined_line", "coverage_confirmed"})
        matched, exclusions = evaluate_field(
            samples, history, args.date, profile, [row.model_dump() for row in planned.rows]
        )
        result = {
            "date": args.date.isoformat(),
            "dataKind": "synthetic" if args.synthetic else "user-supplied field inputs",
            "summary": metrics(matched),
            "matched": matched,
            "excluded": exclusions,
        }
        with args.output.open("x", encoding="utf-8") as target:
            json.dump(result, target, allow_nan=False, indent=2)
    except (ValueError, OSError, wait_model.ModelLoadError) as error:
        parser.exit(1, f"Field analysis failed: {error}\n")
    print(f"Analysis complete: {len(matched)} matched and {len(exclusions)} excluded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
