"""LLM output schemas (03 §6).

Prep-stage (E-02), rule (E-03) and explain (E-04) shapes.
"""

import datetime as dt
from typing import Annotated, Literal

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


# --- explain (03 §4.7) -------------------------------------------------------------------------
# Hypotheses carry a check the code runs; the model never states the outcome (supported,
# refuted, ...). Only these three tools may be named, and each has its own argument model so
# an unknown tool or an unknown argument fails at the schema, not in the executor.


class QueryActualsArgs(LlmOutput):
    metric: str = Field(min_length=1)  # business metric key; code checks it against the project
    period_from: dt.date
    period_to: dt.date


class ClauseFilterArgs(LlmOutput):
    """Smallest useful filter for `search_clauses`; more fields wait for a documented need."""

    clause_type: ClauseTypeKey | None = None


class SearchClausesArgs(LlmOutput):
    query: str = Field(min_length=1, max_length=300)
    # Result count, not a business number: bounded so a model cannot ask for the whole corpus.
    k: int = Field(default=5, ge=1, le=10)
    filters: ClauseFilterArgs = Field(default_factory=ClauseFilterArgs)


class GetClauseArgs(LlmOutput):
    evidence_id: str = Field(min_length=1)


class QueryActualsCheck(LlmOutput):
    tool: Literal["query_actuals"]
    args: QueryActualsArgs


class SearchClausesCheck(LlmOutput):
    tool: Literal["search_clauses"]
    args: SearchClausesArgs


class GetClauseCheck(LlmOutput):
    tool: Literal["get_clause"]
    args: GetClauseArgs


HypothesisCheck = Annotated[
    QueryActualsCheck | SearchClausesCheck | GetClauseCheck, Field(discriminator="tool")
]


class Hypothesis(LlmOutput):
    # Key of the project's cause dictionary; None when the dictionary has no fitting entry.
    cause_key: str | None = None
    # Korean; a possibility to check, never a conclusion.
    statement: str = Field(min_length=1)
    check: HypothesisCheck
    # Only ids that were in the input; may be empty.
    evidence_ids: list[str] = Field(default_factory=list)


class HypothesisSet(LlmOutput):
    hypotheses: list[Hypothesis] = Field(min_length=1, max_length=5)


# "현지 AM·O&M" of 04_AGENT_WORKFLOW 05 step 9. The two user roles (operator, reviewer) are
# internal people and never question recipients, so they are not reused here.
QuestionRole = Literal["asset_manager", "om_contractor"]


class Question(LlmOutput):
    to_role: QuestionRole
    text: str = Field(min_length=1)
    # Why this is asked (Korean); shown next to the question.
    reason: str = Field(min_length=1)


class QuestionSet(LlmOutput):
    questions: list[Question] = Field(default_factory=list, max_length=10)


class DraftSentence(LlmOutput):
    sentence: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class DraftParagraphs(LlmOutput):
    # A paragraph is a list of sentences (03 §4.8); code checks every sentence.
    paragraphs: list[Annotated[list[DraftSentence], Field(min_length=1)]] = Field(min_length=1)
