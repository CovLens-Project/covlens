"""LLM output schemas (03 §6).

Prep-stage (E-02) and rule (E-03) shapes are final. Explain tasks (E-04) keep minimal
shapes with defaults until they land.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LlmOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


# Mirrors domain/clause_types.yaml (11 types + not_applicable). A test compares the two so
# the enum cannot drift; a literal keeps the JSON schema and mypy simple.
ClauseTypeKey = Literal[
    "completion_obligation",
    "dividend_condition",
    "grid_constraint",
    "interconnector_availability",
    "production_shortfall",
    "contract_price",
    "termination_event",
    "event_of_default",
    "reporting_obligation",
    "change_in_law",
    "cure_period",
    "not_applicable",
]

# Categorical on purpose: a model-made number must not become a threshold anywhere (rule 1).
Confidence = Literal["high", "medium", "low"]


class ClauseLabel(LlmOutput):
    clause_id: str
    label: ClauseTypeKey
    confidence: Confidence


class ClauseLabels(LlmOutput):
    labels: list[ClauseLabel] = Field(default_factory=list)


class XrefCheckItem(LlmOutput):
    ref_id: str
    matches: bool
    # Korean explanation, empty when the reference fits its target.
    mismatch_reason: str = ""
    # Clause number (as written in the document) that the sentence seems to mean.
    suggested_target: str | None = None


class XrefCheck(LlmOutput):
    checks: list[XrefCheckItem] = Field(default_factory=list)


class ClauseTranslation(LlmOutput):
    clause_id: str
    # Numbers are never returned separately; the code checks them inside this text (D-22).
    text_ko: str


class ClauseTranslations(LlmOutput):
    translations: list[ClauseTranslation] = Field(default_factory=list)


class MappingProposal(LlmOutput):
    metric_key: str
    # Index into the row-label list that was sent; None when no row fits.
    # Cell values are neither received nor returned (Q-04).
    row_index: int | None = None
    reason: str = ""


class MappingProposals(LlmOutput):
    proposals: list[MappingProposal] = Field(default_factory=list)


# Minimal set from 02: level checks, a range, and a deadline. Anything else is `ambiguous`.
Comparator = Literal[">=", "<=", ">", "<", "==", "between", "by_date"]


class Threshold(LlmOutput):
    """Reference value as written in the quote.

    The one place a model-written number is allowed (E-03): `value` and `upper` are strings
    copied from the quote, and code rejects the rule unless the same number is inside the
    quote (03 §4.5 `validate`). They never feed a calculation without that check (rule 1).
    """

    value: str = Field(min_length=1)
    # Second bound for `between`; None otherwise.
    upper: str | None = None
    # Unit or scale as written ("%", "months", "MW"); empty when the quote gives none.
    unit: str = ""


class Deduction(LlmOutput):
    """Something the clause excludes or allows, e.g. a permitted outage."""

    label: str
    # Korean explanation for the reviewer.
    description: str


class RuleDraft(LlmOutput):
    slot_key: str
    metric: str
    comparator: Comparator
    threshold: Threshold
    period: str | None = None
    deductions: list[Deduction] = Field(default_factory=list)
    # Short Korean description of what follows when the rule is not met.
    consequence: str | None = None
    formula_id: str | None = None
    input_refs: list[str] = Field(default_factory=list)
    # Verbatim copy from one of the evidence texts; code checks the position.
    quote: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)
    ambiguous: bool = False
    # Korean reason; required when `ambiguous` (checked by code so a retry can carry feedback).
    ambiguity_note: str = ""


class Interpretation(LlmOutput):
    """One reading of an ambiguous clause (01, 05 "two readings"). Core RuleDraft fields only."""

    label: str
    # Korean description; matches RuleInterpretation.description in the API contract.
    description: str
    metric: str
    comparator: Comparator
    threshold: Threshold
    deductions: list[Deduction] = Field(default_factory=list)
    formula_id: str | None = None
    evidence_ids: list[str] = Field(min_length=1)


class InterpretationSet(LlmOutput):
    interpretations: list[Interpretation] = Field(min_length=2)


class Hypothesis(LlmOutput):
    statement: str
    evidence_ids: list[str] = Field(default_factory=list)


class HypothesisSet(LlmOutput):
    hypotheses: list[Hypothesis] = Field(default_factory=list)


class QuestionSet(LlmOutput):
    questions: list[str] = Field(default_factory=list)


class DraftParagraphs(LlmOutput):
    paragraphs: list[str] = Field(default_factory=list)
