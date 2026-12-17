"""Payload builders and code checks for explain and draft (03 §4.7, §4.8, E-04).

The model proposes hypotheses (with a tool check the code runs), questions and report
sentences; code decides what is allowed to stand. Numbers in the payloads are strings the
code already formatted, and numbers in a draft are checked back against the code's results
(rule 1). Nothing here raises on a bad answer: problems come back as lists of issues so the
caller can regenerate once or hand the rest to a person (03 §4.8).
"""

import json
import re
from collections.abc import Collection, Iterable, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from covlens.domain.names_ko import (
    DECISION_ACTION,
    EVIDENCE_KIND,
    HYPOTHESIS_OUTCOME,
    REASON,
    VERDICT,
    fact_name,
    factor_name,
)
from covlens.domain.types import EvidenceKind, HypothesisOutcome
from covlens.llm.backend import LlmPayload
from covlens.llm.prep import MetricInfo, clip
from covlens.llm.rules import EvidenceItem
from covlens.llm.schemas import (
    DraftParagraphs,
    GetClauseCheck,
    Hypothesis,
    QueryActualsCheck,
    SearchClausesCheck,
)
from covlens.llm.translation_check import NUM, REF_BARE, REF_KEYWORD, blank, canon, dates_with_spans

MAX_FACTS = 30
MAX_CAUSES = 30
MAX_EVIDENCE_ITEMS = 8
MAX_EVIDENCE_CHARS = 1500  # same cap as one clause in prep (Q-04: excerpts, never documents)
MAX_EVIDENCE_REFS = 40  # draft sees ids and labels only, so the cap can be wider
MAX_HYPOTHESES = 5
MAX_DECISIONS = 10
MAX_FEEDBACK = 20
MAX_LABEL_CHARS = 120
MAX_TEXT_CHARS = 300

FORBIDDEN_PHRASES_PATH = (
    Path(__file__).resolve().parents[1] / "domain" / "forbidden_phrases.ko.yaml"
)


def _dump(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=None)


# --- payload inputs ----------------------------------------------------------------------------


class Fact(BaseModel):
    """One number the code produced, already formatted. The model may quote it, not change it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str
    value: str
    unit: str = ""
    # Where the number comes from, so a sentence can cite it; empty when it has no evidence id.
    evidence_id: str = ""
    # What the draft calls the number and what it means, so no key reaches a sentence (I-49 (3)).
    name_ko: str = ""
    description_ko: str = ""


class FindingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    item_key: str
    verdict: str  # English code; the prompt never asks the model to change it
    reason_codes: list[str] = []
    # Calc results and reference values, as the code formatted them.
    facts: list[Fact] = []
    unexplained: bool = False


class CauseInfo(BaseModel):
    """Entry of the project's cause dictionary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    name_ko: str


class HypothesisResult(BaseModel):
    """A hypothesis after the code ran its check; the outcome is the code's."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    statement: str
    outcome: HypothesisOutcome
    evidence_ids: list[str] = []


class EvidenceRef(BaseModel):
    """What the draft may cite: an id and a short label, never the text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str
    kind: EvidenceKind
    label: str = ""


class DecisionNote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    item_key: str
    decision: str
    reason: str = ""


def _draft_finding(finding: FindingSummary, *, group_digits: bool = False) -> dict[str, object]:
    """Names, not codes: the draft prompt sees Korean names only (I-49 (3)).

    The item key is left out on purpose: the code names the section, and the key would only
    invite the model to write it.
    """
    return {
        "verdict": VERDICT.get(finding.verdict, finding.verdict),
        "reasons": [REASON.get(c, c) for c in finding.reason_codes],
        "unexplained": finding.unexplained,
        "facts": [
            {
                "name": f.name_ko or fact_name(f.label)[0],
                "meaning": f.description_ko or fact_name(f.label)[1],
                "value": format_number(f.value) if group_digits else f.value,
                "unit": f.unit,
                "evidence_id": f.evidence_id,
            }
            for f in finding.facts[:MAX_FACTS]
        ],
    }


def format_number(value: str) -> str:
    """How a number reads in the model's input: "11658780.00" -> "11,658,780".

    Grouping is added and trailing zeros after the point are dropped (I-49: "823,480.0" in a
    sentence). Neither changes the value: the number check reads the shown form back and
    compares at the digits shown (`_number_allowed`).
    """
    text = value.strip()
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return value
    sign = "-" if text.startswith("-") else ""
    whole, _, frac = text.lstrip("-").partition(".")
    frac = frac.rstrip("0")
    return f"{sign}{int(whole):,}" + (f".{frac}" if frac else "")


def _named_finding(finding: FindingSummary) -> dict[str, object]:
    """Finding for the hypothesis and question prompts: names and grouped numbers, no codes."""
    return _draft_finding(finding, group_digits=True)


def _named_results(results: Sequence[HypothesisResult]) -> list[dict[str, object]]:
    return [
        {**r, "outcome": HYPOTHESIS_OUTCOME.get(str(r["outcome"]), r["outcome"])}
        for r in _results(results)
    ]


def _results(results: Sequence[HypothesisResult]) -> list[dict[str, object]]:
    return [
        {
            "statement": clip(r.statement, MAX_TEXT_CHARS),
            "outcome": r.outcome.value,
            "evidence_ids": r.evidence_ids,
        }
        for r in results[:MAX_HYPOTHESES]
    ]


def build_hypotheses_payload(
    finding: FindingSummary,
    factors: Sequence[Fact],
    causes: Sequence[CauseInfo],
    evidence: Sequence[EvidenceItem],
    *,
    metrics: Sequence[MetricInfo] = (),
    prior_feedback: Sequence[str] = (),
) -> LlmPayload:
    """Fixed context first (cacheable), the per-finding facts last (03 §6).

    The finding and the factors carry Korean names, never the keys (D-06 / I-49). Only the
    metric and cause keys stay in the fixed context: the check arguments and `cause_key`
    must be written with them, and the prompt forbids them in a sentence.
    """
    fixed = (
        "metrics (query_actuals may use these keys only):\n"
        + _dump([{"key": m.key, "name_ko": m.name_ko, "unit": m.unit} for m in metrics])
        + "\ncause_dictionary (cause_key must be one of these keys or null):\n"
        + _dump([{"key": c.key, "name_ko": c.name_ko} for c in causes[:MAX_CAUSES]])
    )
    body = {
        "finding": _named_finding(finding),
        "factor_breakdown": [
            {
                "name": f.name_ko or factor_name(f.label)[0],
                "meaning": f.description_ko or factor_name(f.label)[1],
                "value": format_number(f.value),
                "unit": f.unit,
            }
            for f in factors[:MAX_FACTS]
        ],
        "evidence": [
            {
                "evidence_id": e.evidence_id,
                "label": e.label,
                "text": clip(e.text, MAX_EVIDENCE_CHARS),
            }
            for e in evidence[:MAX_EVIDENCE_ITEMS]
        ],
    }
    if prior_feedback:
        body["prior_feedback"] = [clip(f, MAX_TEXT_CHARS) for f in prior_feedback[:MAX_FEEDBACK]]
    return LlmPayload(input=_dump(body), fixed_context=fixed)


def build_questions_payload(
    finding: FindingSummary, results: Sequence[HypothesisResult]
) -> LlmPayload:
    """Only hypotheses the data could not settle need a question (04_AGENT_WORKFLOW 05 step 9)."""
    open_ones = [
        r
        for r in results
        if r.outcome in (HypothesisOutcome.NO_EVIDENCE, HypothesisOutcome.UNCERTAIN)
    ]
    body = {"finding": _named_finding(finding), "open_hypotheses": _named_results(open_ones)}
    return LlmPayload(input=_dump(body))


def build_draft_payload(
    finding: FindingSummary,
    results: Sequence[HypothesisResult],
    evidence_refs: Sequence[EvidenceRef],
    decisions: Sequence[DecisionNote] = (),
    prior_feedback: Sequence[str] = (),
) -> LlmPayload:
    """Verdict, cause and decision rows only (03 §4.8); no clause text, no model values.

    `prior_feedback` lists what the code found wrong in the first answer (the one regeneration).
    """
    fixed = "evidence_refs (cite these ids only):\n" + _dump(
        [
            {
                "evidence_id": r.evidence_id,
                "kind": EVIDENCE_KIND.get(r.kind.value, r.kind.value),
                "label": clip(r.label, MAX_LABEL_CHARS),
            }
            for r in evidence_refs[:MAX_EVIDENCE_REFS]
        ]
    )
    body = {
        "finding": _draft_finding(finding, group_digits=True),
        "hypotheses": [
            {
                "statement": h["statement"],
                "outcome": HYPOTHESIS_OUTCOME.get(str(h["outcome"]), h["outcome"]),
                "evidence_ids": h["evidence_ids"],
            }
            for h in _results(results)
        ],
        "decisions": [
            {
                "decision": DECISION_ACTION.get(d.decision, d.decision),
                "reason": clip(d.reason, MAX_TEXT_CHARS),
            }
            for d in decisions[:MAX_DECISIONS]
        ],
    }
    if prior_feedback:
        body["prior_feedback"] = [clip(f, MAX_TEXT_CHARS) for f in prior_feedback[:MAX_FEEDBACK]]
    return LlmPayload(input=_dump(body), fixed_context=fixed)


# --- hypothesis checks (03 §4.7) ----------------------------------------------------------------

HypothesisIssueCode = Literal[
    "unknown_metric",
    "period_reversed",
    "unknown_evidence_id",
    "unknown_cause_key",
]


class HypothesisIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: HypothesisIssueCode
    field: str
    detail: str = ""  # the offending key or id, never a whole text


def validate_hypothesis_check(
    check: QueryActualsCheck | SearchClausesCheck | GetClauseCheck,
    metric_keys: Collection[str],
    known_evidence_ids: Collection[str],
) -> list[HypothesisIssue]:
    """Meaning checks after the schema: the tool and its argument names are already valid."""
    issues: list[HypothesisIssue] = []
    if isinstance(check, QueryActualsCheck):
        args = check.args
        if args.metric not in set(metric_keys):
            issues.append(
                HypothesisIssue(
                    code="unknown_metric", field="check.args.metric", detail=args.metric
                )
            )
        if args.period_to < args.period_from:
            issues.append(HypothesisIssue(code="period_reversed", field="check.args.period_to"))
    elif isinstance(check, GetClauseCheck) and check.args.evidence_id not in set(
        known_evidence_ids
    ):
        issues.append(
            HypothesisIssue(
                code="unknown_evidence_id",
                field="check.args.evidence_id",
                detail=check.args.evidence_id,
            )
        )
    return issues


def validate_hypothesis(
    hypothesis: Hypothesis,
    metric_keys: Collection[str],
    known_evidence_ids: Collection[str],
    cause_keys: Collection[str],
) -> list[HypothesisIssue]:
    issues = validate_hypothesis_check(hypothesis.check, metric_keys, known_evidence_ids)
    known = set(known_evidence_ids)
    issues += [
        HypothesisIssue(code="unknown_evidence_id", field="evidence_ids", detail=i)
        for i in hypothesis.evidence_ids
        if i not in known
    ]
    if hypothesis.cause_key is not None and hypothesis.cause_key not in set(cause_keys):
        issues.append(
            HypothesisIssue(
                code="unknown_cause_key", field="cause_key", detail=hypothesis.cause_key
            )
        )
    return issues


# --- draft checks (03 §4.8) ---------------------------------------------------------------------

DraftIssueKind = Literal[
    "missing_evidence",
    "unknown_evidence",
    "number_mismatch",
    "date_mismatch",
    "forbidden_phrase",
]


class DraftIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: DraftIssueKind
    paragraph: int
    sentence: int | None = None
    detail: str = ""  # the offending id, number, date or phrase


@cache
def _forbidden_from_file() -> tuple[str, ...]:
    data = yaml.safe_load(FORBIDDEN_PHRASES_PATH.read_text(encoding="utf-8"))
    return tuple(entry["phrase"] for entry in data["phrases"])


def load_forbidden_phrases() -> list[str]:
    return list(_forbidden_from_file())


# Clause references written the Korean way ("제10.1조"), which the translation check does not know.
_KO_REF = re.compile(r"제\s*\d+(?:\.\d+)*\s*(?:조|항|호)(?:\s*제?\s*\d+\s*(?:항|호))*")
# Calendar labels name a period; they are not computed values. Full dates are still checked.
_CALENDAR_LABEL = re.compile(r"(?<!\d)\d{1,4}\s*(?:년|월|분기)|\bQ[1-4]\b")
# Item and outage ids ("OUT-2025-02", "completion_obligation"): their digits name a thing, they
# are not values the code computed (I-48 P7). Runs of ASCII only, so Korean particles end them.
# Not when a digit group follows ("MWh-9,817,920" is a unit and a number, not an ID).
_ID_TOKEN = re.compile(r"(?<![A-Za-z\d_])[A-Za-z][A-Za-z\d_]*(?:-[A-Za-z\d_]+)++(?![,.]\d)")
_NUMBER = re.compile(rf"(?<![A-Za-z\d.,])({NUM})(\s*(?:%|퍼센트))?")


def extract_numbers(sentence: str) -> tuple[list[date], list[tuple[str, bool]]]:
    """Dates, then (number text, is_percent) pairs. Dates and references are not loose numbers."""
    # Ids go first: "OUT-2025-03" would otherwise read as a year-month date.
    rest = blank(sentence, [m.span() for m in _ID_TOKEN.finditer(sentence)])
    dates_found = dates_with_spans(rest)
    rest = blank(rest, [span for _, span, _ in dates_found])
    for pattern in (REF_KEYWORD, REF_BARE, _KO_REF, _CALENDAR_LABEL):
        rest = blank(rest, [m.span() for m in pattern.finditer(rest)])
    numbers = [(m[1], m[2] is not None) for m in _NUMBER.finditer(rest)]
    return [d for d, _, _ in dates_found], numbers


def _number_allowed(token: str, percent: bool, allowed: Iterable[Decimal]) -> bool:
    """Equal after rounding the code's value to the digits the sentence shows."""
    try:
        shown = Decimal(canon(token))
    except InvalidOperation:
        return False
    digits = max(-shown.as_tuple().exponent, 0)  # type: ignore[operator]
    step = Decimal(1).scaleb(-digits)
    for value in allowed:
        # A ratio from calc (0.934) may be written as a percentage (93.4%).
        for candidate in (value, value * 100) if percent else (value,):
            try:
                if candidate.quantize(step, rounding=ROUND_HALF_UP) == shown:
                    return True
            except InvalidOperation:
                continue
    return False


def validate_draft(
    paragraphs: DraftParagraphs,
    run_evidence_ids: Collection[str],
    allowed_numbers: Collection[Decimal | date],
    forbidden_phrases: Iterable[str],
) -> list[DraftIssue]:
    """The four checks of 03 §4.8. An empty list means the draft passed.

    `allowed_numbers` holds the calc results and rule reference values (Decimal) and dates
    (date) the code produced. A number matches when it equals the allowed value rounded to the
    digits written in the sentence.
    """
    known = set(run_evidence_ids)
    numbers = [v for v in allowed_numbers if isinstance(v, Decimal)]
    allowed_dates = {v for v in allowed_numbers if isinstance(v, date)}
    phrases = [(p, re.sub(r"\s+", "", p)) for p in forbidden_phrases]
    issues: list[DraftIssue] = []

    for p, paragraph in enumerate(paragraphs.paragraphs):
        for s, item in enumerate(paragraph):
            if not item.evidence_ids:
                issues.append(DraftIssue(kind="missing_evidence", paragraph=p, sentence=s))
            issues += [
                DraftIssue(kind="unknown_evidence", paragraph=p, sentence=s, detail=i)
                for i in item.evidence_ids
                if i not in known
            ]
            found_dates, found_numbers = extract_numbers(item.sentence)
            issues += [
                DraftIssue(kind="date_mismatch", paragraph=p, sentence=s, detail=d.isoformat())
                for d in found_dates
                if d not in allowed_dates
            ]
            issues += [
                DraftIssue(
                    kind="number_mismatch",
                    paragraph=p,
                    sentence=s,
                    detail=token + ("%" if percent else ""),
                )
                for token, percent in found_numbers
                if not _number_allowed(token, percent, numbers)
            ]
            squashed = re.sub(r"\s+", "", item.sentence)
            issues += [
                DraftIssue(kind="forbidden_phrase", paragraph=p, sentence=s, detail=phrase)
                for phrase, key in phrases
                if key and key in squashed
            ]
    return issues
