"""Stored shapes of a report draft and its validation result (03 §4.8, 05 §2.6).

The checks themselves (evidence, numbers and dates, forbidden phrases) are in
`llm/explain.py::validate_draft` (E-04); `graph/draft_core.py` runs them per paragraph. This
module is the pure part: what `report_drafts.sections` and `.validation` hold, and the
plain-English text of each problem code. The API (F-05) reads and writes these shapes, and
the screen puts Korean on the codes. Nothing here changes a number: a problem is only marked.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DraftIssueCode = Literal[
    "missing_evidence",
    "unknown_evidence",
    "number_mismatch",
    "date_mismatch",
    "forbidden_phrase",
    "code_token",
    "paragraph_empty",
]

_MESSAGES: dict[str, str] = {
    "missing_evidence": "The sentence cites no evidence.",
    "unknown_evidence": "The sentence cites evidence that is not part of this run.",
    "number_mismatch": "A number in the sentence matches no calculated or rule value.",
    "date_mismatch": "A date in the sentence matches no date of this run.",
    "forbidden_phrase": "The sentence states a legal conclusion that the tool must not make.",
    "code_token": "The sentence shows a code or key; write its Korean name instead.",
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


# Codes and keys the model must put in Korean (I-49 (3)). Lookarounds are ASCII-only so a Korean
# particle after a token ("delay_days는") does not hide it. Document ids ("OUT-2025-03"), clause
# numbers ("10.1(k)") and units ("MWh") have no underscore and no listed prefix, so they pass.
_ASCII_EDGE = r"(?<![A-Za-z0-9_.-])", r"(?![A-Za-z0-9_])"
_CODE_TOKENS = (
    # Reason codes, slot and metric keys, calc result keys: any snake_case identifier.
    re.compile(rf"{_ASCII_EDGE[0]}[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+{_ASCII_EDGE[1]}"),
    # Formula ids and result paths such as "vl.margin_to_min" or "rule.threshold.value".
    re.compile(
        rf"{_ASCII_EDGE[0]}(?:vl|at|rule|consistency|compliance|deviation)"
        rf"\.[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*"
    ),
    # Verdict and flag codes. Plain "normal" is a Spanish word too, so only the quoted form.
    re.compile(
        rf"{_ASCII_EDGE[0]}(?:caution|undeterminable|provisional|unexplained){_ASCII_EDGE[1]}"
    ),
    re.compile(r"[(\"'`]normal[)\"'`]"),
)


def find_code_tokens(sentence: str) -> list[str]:
    """Codes and English keys a reader should have seen as Korean names, in order, no repeats."""
    found: list[str] = []
    for pattern in _CODE_TOKENS:
        for match in pattern.finditer(sentence):
            token = match.group(0).strip("()\"'`")
            if token not in found:
                found.append(token)
    return found
