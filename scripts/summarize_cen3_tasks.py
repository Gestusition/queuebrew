"""Summarize a QueueBrew task sheet while keeping participant-level data local."""

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

TASKS = ("shift-plan", "wait-estimate", "scenarios", "kpis")
OUTCOMES = ("unassisted", "assisted", "incomplete", "stopped")


def summarize(file: Path) -> dict:
    tasks = {task: {outcome: [] for outcome in OUTCOMES} for task in TASKS}
    with file.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {"participant_code", "task_id", "elapsed_seconds", "success", "outcome"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Use the CEN-3 task sheet with its original column headers.")
        seen = set()
        for row in reader:
            code = (row["participant_code"] or "").strip()
            task = (row["task_id"] or "").strip()
            outcome = (row["outcome"] or "").strip()
            if not code or task not in TASKS or outcome not in OUTCOMES:
                raise ValueError(f"Row {reader.line_num} has an invalid participant, task or outcome.")
            if (code, task) in seen:
                raise ValueError(f"Row {reader.line_num} repeats the same participant and task.")
            success = "yes" if outcome in {"unassisted", "assisted"} else "no"
            if (row["success"] or "").strip().lower() != success:
                raise ValueError(f"Row {reader.line_num} has conflicting success and outcome values.")
            try:
                elapsed = float(row["elapsed_seconds"])
            except (TypeError, ValueError) as error:
                raise ValueError(f"Row {reader.line_num} needs elapsed seconds.") from error
            if not math.isfinite(elapsed) or not 0 < elapsed <= 300:
                raise ValueError(f"Row {reader.line_num} has elapsed seconds outside (0, 300].")
            tasks[task][outcome].append(elapsed)
            seen.add((code, task))

    report = {}
    for task, outcomes in tasks.items():
        counts = {name: len(values) for name, values in outcomes.items()}
        attempts = sum(counts.values())
        report[task] = {
            "attempts": attempts,
            "outcomes": counts,
            "unassistedCompletionRate": counts["unassisted"] / attempts if attempts else None,
            "medianUnassistedSeconds": median(outcomes["unassisted"]) if counts["unassisted"] else None,
            "medianAssistedSeconds": median(outcomes["assisted"]) if counts["assisted"] else None,
        }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_sheet", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.task_sheet), indent=2, allow_nan=False))
