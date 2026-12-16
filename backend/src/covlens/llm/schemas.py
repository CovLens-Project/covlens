"""LLM output schemas (03 §6).

Prep-stage shapes are final (E-02). Rule and explain tasks (E-03, E-04) keep minimal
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


class RuleDraft(LlmOutput):
    quote: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    formula_id: str | None = None
    ambiguous: bool = False


class Interpretation(LlmOutput):
    label: str
    summary: str = ""
    evidence_ids: list[str] = Field(default_factory=list)


class InterpretationSet(LlmOutput):
    interpretations: list[Interpretation] = Field(default_factory=list)


class Hypothesis(LlmOutput):
    statement: str
    evidence_ids: list[str] = Field(default_factory=list)


class HypothesisSet(LlmOutput):
    hypotheses: list[Hypothesis] = Field(default_factory=list)


class QuestionSet(LlmOutput):
    questions: list[str] = Field(default_factory=list)


class DraftParagraphs(LlmOutput):
    paragraphs: list[str] = Field(default_factory=list)
