import unittest

from analytical import AnalyticalInput, erlang_c, evaluate
from pydantic import ValidationError


class AnalyticalTest(unittest.TestCase):
    def test_reference_examples(self):
        single = erlang_c(30, 60, 1)
        self.assertAlmostEqual(single["utilization"], 0.5)
        self.assertAlmostEqual(single["probabilityOfWaiting"], 0.5)
        self.assertAlmostEqual(single["waitMinutes"], 1)
        double = erlang_c(60, 60, 2)
        self.assertAlmostEqual(double["probabilityOfWaiting"], 1 / 3)
        self.assertAlmostEqual(double["waitMinutes"], 1 / 3)
        self.assertAlmostEqual(erlang_c(60, 60, 3)["probabilityOfWaiting"], 1 / 11)

    def test_stability_target_and_near_capacity(self):
        self.assertEqual(erlang_c(0, 60, 1)["waitMinutes"], 0)
        for arrivals in (60, 61):
            self.assertIsNone(erlang_c(arrivals, 60, 1)["waitMinutes"])
        self.assertGreater(erlang_c(59.999, 60, 1)["waitMinutes"], 1000)
        result = evaluate(AnalyticalInput(arrivalsPerHour=60, serviceSeconds=60, servers=1, targetWaitMinutes=0.5))
        self.assertFalse(result["selected"]["stable"])
        self.assertEqual(result["suggestedServers"], 2)

    def test_rejects_invalid_inputs(self):
        values = {"arrivalsPerHour": 30, "serviceSeconds": 60, "servers": 1}
        for invalid in ({"servers": True}, {"servers": 0}, {"arrivalsPerHour": -1}, {"serviceSeconds": float("nan")}):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                AnalyticalInput.model_validate(values | invalid)
