import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scripts.summarize_cen3_tasks import summarize
from scripts.validate_ie_waits import BACKEND, Profile, evaluate_field, metrics, zoned


class Report4AnalysisTest(unittest.TestCase):
    def test_excludes_duplicate_matches_and_future_availability(self):
        profile = Profile.model_validate_json((BACKEND / "cafeteria.default.json").read_text(encoding="utf-8"))
        entry = zoned("2026-11-30T12:00:00+03:00")
        data = {
            "entry_at": "2026-11-30T12:00:00+03:00",
            "payment_at": "2026-11-30T12:03:00+03:00",
            "joined_line": "yes",
            "coverage_confirmed": "yes",
        }
        near = (entry, entry)
        late = (zoned("2026-11-30T11:58:00+03:00"), zoned("2026-11-30T12:01:00+03:00"))
        with patch("scripts.validate_ie_waits.wait_model.estimates_for_entries", return_value=[1]) as predict:
            matched, excluded = evaluate_field(
                [
                    dict(data, sample_id="S1"),
                    dict(data, sample_id="S2"),
                    dict(data, sample_id="S3", coverage_confirmed="no"),
                ],
                [late, near],
                date(2026, 11, 30),
                profile,
                [],
            )
        self.assertEqual(predict.call_args.args[0], [720])
        self.assertEqual(metrics(matched)["matched"], 1)
        self.assertEqual(metrics(matched)["adjustedShareWithin5Minutes"], 1)
        self.assertEqual(len(excluded), 2)

    def test_usability_medians_do_not_include_failed_attempts_or_identifiers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.csv"
            path.write_text(
                "participant_code,task_id,elapsed_seconds,success,outcome\n"
                "p1,kpis,30,yes,unassisted\n"
                "p2,kpis,90,yes,assisted\n"
                "p3,kpis,120,no,incomplete\n",
                encoding="utf-8",
            )
            result = summarize(path)["kpis"]
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(result["medianUnassistedSeconds"], 30)
        self.assertEqual(result["medianAssistedSeconds"], 90)
        self.assertAlmostEqual(result["unassistedCompletionRate"], 1 / 3)
