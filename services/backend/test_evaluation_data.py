import json
import unittest

from evaluation_data import ARTIFACT, Evaluation, read_evaluation
from pydantic import ValidationError


class EvaluationTest(unittest.TestCase):
    def test_supplied_reference(self):
        report = read_evaluation()
        self.assertEqual(report.averageDailyCustomers, 470)
        self.assertEqual(report.scenarios[4].averageWaitMinutes, 1.51866)
        self.assertEqual(report.scenarios[4].extraStaffMinutes, 120)
        self.assertEqual(report.scenarios[5].extraStaffMinutes - report.scenarios[4].extraStaffMinutes, 60)
        self.assertIsNone(report.comparisons["S0"][0].ciLow)
        self.assertAlmostEqual(report.matchedS4.arenaComparison.ieMinusArenaMinutes, 0.198526)

    def test_schema_and_tally_reject_invalid_values(self):
        raw = json.loads(ARTIFACT.read_text(encoding="utf-8"))
        mutations = (
            lambda data: data["scenarios"].pop(),
            lambda data: data["scenarios"][2].update(shareOverFive=1.1),
            lambda data: data["scenarios"][5].update(recommended=True),
            lambda data: data["comparisons"]["S1"][0].update(diff=5),
            lambda data: data["comparisons"]["S0"][0].update(ciLow=-2, ciHigh=2),
            lambda data: data["matchedS4"].update(completed=100_000),
        )
        for corrupt in mutations:
            data = json.loads(json.dumps(raw))
            corrupt(data)
            with self.assertRaises(ValidationError):
                Evaluation.model_validate_json(json.dumps(data))
