"""Validated, source-attributed Arena and IE evaluation artifact."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ARTIFACT = Path(__file__).with_name("arena-evaluation.json")
ScenarioID = Literal["S0", "S1", "S2", "S3", "S4", "S5"]
Measure = Literal["avg_wait", "pct_over_5", "wq_soup", "wq_main", "wq_payment"]
NonNegative = Annotated[float, Field(ge=0)]
Share = Annotated[float, Field(ge=0, le=1)]
Count = Annotated[int, Field(gt=0)]
SCENARIOS = ("S0", "S1", "S2", "S3", "S4", "S5")
MEASURES = ("avg_wait", "pct_over_5", "wq_soup", "wq_main", "wq_payment")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, str_min_length=1, str_max_length=300)


class Utilization(Strict):
    soup: Share
    main: Share
    payment: Share


class Scenario(Strict):
    id: ScenarioID
    definition: str
    extraStaffMinutes: NonNegative
    extraPeople: Annotated[int, Field(ge=0)]
    recommended: bool
    averageWaitMinutes: NonNegative
    shareOverFive: Share
    replications: Count
    arenaMeanArrivals: NonNegative | None
    source: Literal["Python discrete-event simulation", "Arena simulation"]
    averageWaitHalfWidth: NonNegative
    report: str
    utilization: Utilization | None


class Comparison(Strict):
    measure: Measure
    arena: NonNegative
    python: NonNegative
    diff: float
    arenaReplications: Count
    pythonReplications: Count
    ciLow: float | None
    ciHigh: float | None
    arenaReport: str
    arenaMeanHalfWidth: NonNegative | None
    pythonMeanHalfWidth: NonNegative | None

    @model_validator(mode="after")
    def coherent(self):
        if abs(self.diff - (self.python - self.arena)) > 0.00002:
            raise ValueError("Difference must equal Python minus Arena")
        if (self.ciLow is None) != (self.ciHigh is None):
            raise ValueError("Provide both confidence limits or neither")
        if self.ciLow is not None and not self.ciLow <= self.diff <= self.ciHigh:
            raise ValueError("Confidence limits must contain the difference")
        if self.measure == "pct_over_5" and max(self.arena, self.python) > 1:
            raise ValueError("Service-level values must be shares")
        return self


class Estimate(Strict):
    method: str
    meanWaitMinutes: NonNegative
    mae: NonNegative
    rmse: NonNegative


class CustomerBenchmark(Strict):
    customers: Count
    days: Count
    pythonMeanWaitMinutes: NonNegative
    estimates: Annotated[list[Estimate], Field(min_length=2, max_length=2)]


class MatchedMethod(Strict):
    label: str
    meanWaitMinutes: NonNegative
    differenceMinutes: float
    pairedInterval: tuple[float, float] | None


class ArenaBenchmark(Strict):
    replications: Count
    meanWaitMinutes: NonNegative
    ieMinusArenaMinutes: float
    welchInterval: tuple[float, float]


class MatchedS4(Strict):
    scenario: Literal["S4"]
    days: Count
    seed: int
    arrivals: Count
    completed: Count
    methods: Annotated[list[MatchedMethod], Field(min_length=3, max_length=3)]
    arenaComparison: ArenaBenchmark

    @model_validator(mode="after")
    def cohort_and_intervals(self):
        if self.completed > self.arrivals:
            raise ValueError("Completed customers cannot exceed arrivals")
        low, high = self.arenaComparison.welchInterval
        if not low <= self.arenaComparison.ieMinusArenaMinutes <= high:
            raise ValueError("The Arena interval must contain the difference")
        for method in self.methods:
            if method.pairedInterval:
                low, high = method.pairedInterval
                if not low <= method.differenceMinutes <= high:
                    raise ValueError("Paired limits must contain the difference")
        return self


class Evaluation(Strict):
    averageDailyCustomers: Count
    scenarios: Annotated[list[Scenario], Field(min_length=6, max_length=6)]
    comparisons: dict[ScenarioID, list[Comparison]]
    customerBenchmark: CustomerBenchmark
    matchedS4: MatchedS4

    @model_validator(mode="after")
    def verify_provenance(self):
        if tuple(row.id for row in self.scenarios) != SCENARIOS or set(self.comparisons) != set(SCENARIOS):
            raise ValueError("Supply exactly S0 through S5 in order")
        for scenario in self.scenarios:
            rows = self.comparisons[scenario.id]
            expected = MEASURES[:1] if scenario.id == "S0" else MEASURES
            if tuple(row.measure for row in rows) != expected:
                raise ValueError(f"Invalid measure inventory for {scenario.id}")
            if scenario.recommended != (scenario.id == "S4"):
                raise ValueError("Only S4 is the supplied average-day recommendation")
            if scenario.id == "S0":
                if scenario.source != "Python discrete-event simulation" or rows[0].ciLow is not None:
                    raise ValueError("S0 uses the Python tally and has no comparable interval")
            elif scenario.source != "Arena simulation" or any(row.ciLow is None for row in rows):
                raise ValueError(f"{scenario.id} needs the Arena source with comparable intervals")
        return self


def read_evaluation(path: Path = ARTIFACT) -> Evaluation:
    with path.open("rb") as stream:
        raw = stream.read(128_001)
    if len(raw) > 128_000:
        raise ValueError("Evaluation artifact exceeds size limit")
    return Evaluation.model_validate_json(raw)
