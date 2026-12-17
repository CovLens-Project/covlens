"""Stored shapes of a report draft and its validation result (03 §4.8, 05 §2.6).

The checks themselves (evidence, numbers and dates, forbidden phrases) are in
`llm/explain.py::validate_draft` (E-04); `graph/draft_core.py` runs them per paragraph. This
module is the pure part: what `report_drafts.sections` and `.validation` hold, and the
plain-English text of each problem code. The API (F-05) reads and writes these shapes, and
the screen puts Korean on the codes. Nothing here changes a number: a problem is only marked.
"""

import re
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from covlens.domain.config import load_clause_types, load_project
from covlens.domain.names_ko import FACT_NAMES
from covlens.domain.reason_codes import ReasonCode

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
# particle after a token ("delay_days는") does not hide it. Only identifiers CovLens itself defines
# are blocked: a document title is whatever the user uploaded ("MOCK_PPA_Contract_ES.pdf",
# "Power_Purchase"), so a snake-case shape alone proves nothing. Document ids ("OUT-2025-03"),
# clause numbers ("10.1(k)") and units ("MWh") are not in the known sets, so they pass.
_ASCII_EDGE = r"(?<![A-Za-z0-9_.-])", r"(?![A-Za-z0-9_])"
_SNAKE = re.compile(rf"{_ASCII_EDGE[0]}[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+{_ASCII_EDGE[1]}")
_FILE_EXTENSIONS = frozenset(
    {"pdf", "xlsx", "xls", "docx", "doc", "csv", "txt", "json", "png", "jpg", "pptx"}
)
_CODE_TOKENS = (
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


@cache
def _known_keys() -> frozenset[str]:
    """Reason codes, slot/metric/formula/cause/clause-type keys and calc result keys."""
    keys: set[str] = {str(code) for code in ReasonCode}
    keys.update(load_clause_types().keys)
    for path in (Path(__file__).parent / "projects").glob("*.yaml"):
        project = load_project(path.stem)
        keys.add(project.check_item)
        for slot in project.slots:
            keys.update({slot.slot_key, slot.clause_type})
            keys.update(k for k in (slot.expected_metric, slot.expected_formula) if k)
        keys.update(m.key for m in project.metrics)
        keys.update(project.formulas)
        keys.update(project.model_assumption_metrics)
        keys.update(c.key for c in project.cause_dictionary)
        keys.update(f.decompose_by for f in project.factor_tree)
        keys.update(s.key for subs in project.subitems.values() for s in subs)
    for label in FACT_NAMES:
        keys.update(label.split("."))
    keys.update({"model_assumption", "outage_event", "next_test_date"})
    return frozenset(k for k in keys if "_" in k)


def find_code_tokens(sentence: str, allowed_labels: Iterable[str] = ()) -> list[str]:
    """Codes and English keys a reader should have seen as Korean names, in order, no repeats.

    `allowed_labels` are the evidence labels of the paragraph (document titles, clause numbers,
    cell names): they are shown to the reader as they are, so a token inside one is not a code.
    """
    labels = [label for label in allowed_labels if label]
    known = _known_keys()
    found: list[str] = []

    def add(token: str) -> None:
        if token not in found and not any(token in label for label in labels):
            found.append(token)

    ordered: list[tuple[int, str]] = []  # (position, token); snake keys first, as before
    for match in _SNAKE.finditer(sentence):
        if match.group(0) in known:
            ordered.append((match.start(), match.group(0)))
    for pattern in _CODE_TOKENS:
        for match in pattern.finditer(sentence):
            token = match.group(0).strip("()\"'`")
            if "." in token and token.rsplit(".", 1)[1] in _FILE_EXTENSIONS:
                continue
            ordered.append((match.start(), token))
    for _, token in ordered:
        add(token)
    return found
