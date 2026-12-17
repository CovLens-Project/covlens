from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Evidence, Quantity
from covlens.domain.types import Flag, HypothesisOutcome, Verdict


class FindingRow(ApiModel):
    id: UUID
    run_id: UUID
    input_set_id: UUID
    item_key: str
    title: str
    stage: int
    verdict: Verdict
    reason_codes: list[str]
    flags: list[Flag]
    overridden_by_review: bool = False
    # Names of the rules behind this item, shown under its title in the table.
    rule_titles: list[str] = Field(default_factory=list)
    next_test_date: str | None = None


class Consistency(ApiModel):
    result: str
    model_value: float | None = None
    contract_value: float | None = None


class CalcInput(ApiModel):
    name: str
    value: float
    unit: str | None = None
    evidence_id: str | None = None


# A named calc value: dates arrive as ISO 8601 strings, flags as booleans, counts as numbers.
CalcScalar = bool | float | str | None


class CalcRecord(ApiModel):
    formula_id: str
    formula_version: str | None = None
    inputs: list[CalcInput]
    result: float
    # Every input and every named output of the formula, dates and flags included, so a screen can
    # show them without recomputing (rule 1). `inputs`/`result` keep the numeric view.
    input_values: dict[str, CalcScalar] = Field(default_factory=dict)
    outputs: dict[str, CalcScalar] = Field(default_factory=dict)


class Compliance(ApiModel):
    value: float | None = None
    threshold: float | None = None
    margin: Quantity | None = None
    calc: CalcRecord | None = None


class Deviation(ApiModel):
    value: float
    unit: str
    material: bool


class Hypothesis(ApiModel):
    text: str
    outcome: HypothesisOutcome
    evidence: list[Evidence] = Field(default_factory=list)


class Explanation(ApiModel):
    factors: list[dict[str, object]] = Field(default_factory=list)
    residual_ratio: float | None = None
    unexplained: bool
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)


class InterpretationResult(ApiModel):
    label: str
    description: str
    verdict: Verdict
    calc: CalcRecord | None = None


class FindingDetail(FindingRow):
    consistency: Consistency | None = None
    compliance: Compliance | None = None
    deviation: Deviation | None = None
    evidence: list[Evidence]
    explanation: Explanation | None = None
    interpretation_results: list[InterpretationResult] = Field(default_factory=list)
    # Every calc record of the finding; `compliance.calc` is the one of the item's own formula.
    calcs: list[CalcRecord] = Field(default_factory=list)
    alert_policy_version: str | None = None
