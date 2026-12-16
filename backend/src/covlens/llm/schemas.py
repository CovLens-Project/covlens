"""LLM output schemas (03 §6).

Minimal shapes only: E-02 (prep tasks), E-03 (rule tasks) and E-04 (explain tasks)
fill in the real fields. Every model here has defaults so the fake backend can
return a fixed response before those tasks land.
"""

from pydantic import BaseModel, ConfigDict, Field


class LlmOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClauseLabel(LlmOutput):
    clause_id: str
    label: str


class ClauseLabels(LlmOutput):
    labels: list[ClauseLabel] = Field(default_factory=list)


class XrefCheck(LlmOutput):
    matches: bool = True
    note: str = ""


class ClauseTranslation(LlmOutput):
    clause_id: str
    text_ko: str


class ClauseTranslations(LlmOutput):
    translations: list[ClauseTranslation] = Field(default_factory=list)


class MappingProposal(LlmOutput):
    slot: str
    cell_ref: str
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
