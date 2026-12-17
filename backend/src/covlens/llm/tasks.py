"""Task table (03 §6): task name -> model, effort, output schema, prompt file."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from covlens.llm import schemas

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"

Effort = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class TaskSpec:
    name: str
    model: str
    effort: Effort
    schema: type[BaseModel]
    max_tokens: int = 4096
    # Next task to try after a refusal or failure; None means a person decides (03 §6).
    escalates_to: str | None = None

    @property
    def prompt_file(self) -> str:
        return f"{self.name}.md"

    @property
    def is_sonnet(self) -> bool:
        return self.model == SONNET


_SPECS = (
    TaskSpec("classify_clauses", HAIKU, "low", schemas.ClauseLabels),
    TaskSpec("check_xref", HAIKU, "low", schemas.XrefCheck),
    TaskSpec("translate_clauses", HAIKU, "low", schemas.ClauseTranslations, max_tokens=8192),
    TaskSpec("propose_mapping", HAIKU, "low", schemas.MappingProposals),
    TaskSpec(
        "extract_rule",
        HAIKU,
        "medium",
        schemas.RuleDraft,
        escalates_to="extract_rule_escalated",
    ),
    TaskSpec("extract_rule_escalated", SONNET, "high", schemas.RuleDraft),
    TaskSpec("compare_interpretations", SONNET, "high", schemas.InterpretationSet),
    TaskSpec("hypotheses", HAIKU, "medium", schemas.HypothesisSet),
    TaskSpec("questions", HAIKU, "low", schemas.QuestionSet),
    # 8192: thinking tokens count too, and 4096 cut real answers (I-48 P6).
    TaskSpec("draft_paragraphs", HAIKU, "medium", schemas.DraftParagraphs, max_tokens=8192),
)

TASKS: dict[str, TaskSpec] = {spec.name: spec for spec in _SPECS}


def get_task(name: str) -> TaskSpec:
    try:
        return TASKS[name]
    except KeyError:
        raise KeyError(f"unknown LLM task: {name}") from None
