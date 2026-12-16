"""Stored shapes of a report draft and its validation result (03 §4.8, 05 §2.6).

The checks themselves (evidence, numbers and dates, forbidden phrases) are in
`llm/explain.py::validate_draft` (E-04); `graph/draft_core.py` runs them per paragraph. This
module is the pure part: what `report_drafts.sections` and `.validation` hold, and the
plain-English text of each problem code. The API (F-05) reads and writes these shapes, and
the screen puts Korean on the codes. Nothing here changes a number: a problem is only marked.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DraftIssueCode = Literal[
    "missing_evidence",
    "unknown_evidence",
    "number_mismatch",
    "date_mismatch",
    "forbidden_phrase",
    "paragraph_empty",
]

_MESSAGES: dict[str, str] = {
    "missing_evidence": "The sentence cites no evidence.",
    "unknown_evidence": "The sentence cites evidence that is not part of this run.",
    "number_mismatch": "A number in the sentence matches no calculated or rule value.",
    "date_mismatch": "A date in the sentence matches no date of this run.",
    "forbidden_phrase": "The sentence states a legal conclusion that the tool must not make.",
    "paragraph_empty": "The paragraph has no sentence; write one or remove the paragraph.",
}


class DraftSentenceOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sentence: str
    evidence_ids: list[str]


class DraftParagraphOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The finding the paragraph is about; None for a paragraph a person added.
    item_key: str | None = None
    sentences: list[DraftSentenceOut]


class DraftSections(BaseModel):
    """`report_drafts.sections`. `basis_hash` tells whether the findings changed since."""

    model_config = ConfigDict(extra="forbid")

    version: int = 1
    basis_hash: str
    paragraphs: list[DraftParagraphOut] = Field(default_factory=list)


class DraftIssueOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: DraftIssueCode
    message: str
    paragraph: int
    sentence: int | None = None
    detail: str = ""  # the offending id, number, date or phrase


class DraftValidation(BaseModel):
    """`report_drafts.validation`."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    issues: list[DraftIssueOut]


def make_issue(
    code: DraftIssueCode, paragraph: int, sentence: int | None = None, detail: str = ""
) -> DraftIssueOut:
    return DraftIssueOut(
        code=code, message=_MESSAGES[code], paragraph=paragraph, sentence=sentence, detail=detail
    )


def to_validation(issues: list[DraftIssueOut]) -> DraftValidation:
    return DraftValidation(passed=not issues, issues=issues)
