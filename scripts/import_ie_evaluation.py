"""Validate and import a normalized Report 4 evaluation artifact without replacing files."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "backend"))

from evaluation_data import ARTIFACT, read_evaluation  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="Compare with the bundled artifact")
    action.add_argument("--output", type=Path, help="Write to a new file")
    args = parser.parse_args()
    try:
        evaluation = read_evaluation(args.source)
        if args.check and evaluation != read_evaluation(ARTIFACT):
            raise ValueError("Input differs from the bundled evaluation")
        if args.output:
            with args.output.open("x", encoding="utf-8") as target:
                target.write(evaluation.model_dump_json(indent=2) + "\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Evaluation input rejected: {error}\n")
    print("Validated S0 through S5, source comparisons, and the matched S4 benchmark.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
