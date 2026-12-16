"""Pure rules of `explain` (03 §4.7): who gets explained, which checks may run, what they mean.

No DB, clock, network or LLM here. The node reads rows, runs the tools and writes rows; the
decisions that must be the same every time (rule 1) are these functions:
- a check the model chose is re-validated here and runs only when it names one of three tools;
- the outcome of a hypothesis (supported, refuted, no_evidence, uncertain) comes from the
  tool result, never from the model;
- `unexplained` follows the two conditions of 03 §4.7.
"""

import hashlib
import json
from collections.abc import Collection, Iterable, Mapping
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from covlens.domain.reason_codes import ReasonCode
from covlens.domain.types import Flag, HypothesisOutcome, Verdict
from covlens.llm.explain import HypothesisIssue, validate_hypothesis_check
from covlens.llm.schemas import (
    GetClauseCheck,
    HypothesisCheck,
    QueryActualsCheck,
    SearchClausesCheck,
)

# The only tools a hypothesis may run (03 §4.7). Anything else is rejected, not executed.
ALLOWED_TOOLS: tuple[str, ...] = ("query_actuals", "search_clauses", "get_clause")

_CHECK = TypeAdapter(HypothesisCheck)
_ENERGY_UNITS = {"mwh"}

RejectCode = Literal[
    "tool_not_allowed",
    "invalid_args",
    "unknown_metric",
    "period_reversed",
    "unknown_evidence_id",
]
Check = QueryActualsCheck | SearchClausesCheck | GetClauseCheck


class Rejected(BaseModel):
    """A check the code refused to run; `detail` is a short key or id, never text."""

    model_config = ConfigDict(frozen=True)

    code: RejectCode
    detail: str = ""


def wants_explaining(
    verdict: str, flags: Collection[str], reason_codes: Collection[str], deviation: Any
) -> bool:
    """03 §4.7: a breach, a caution with a material gap, or an item marked for a person."""
    if verdict == Verdict.SUSPECTED_BREACH.value or Flag.HUMAN_CHECK.value in flags:
        return True
    if verdict != Verdict.CAUTION.value:
        return False
    # Same test as the routing in `compare_core.wants_explanation`: a caution that carries a gap
    # to the model is explained, so the node never skips what the router sent it for.
    return deviation is not None or ReasonCode.MATERIAL_DEVIATION.value in reason_codes


def parse_check(
    raw: object,
    metric_keys: Collection[str],
    known_evidence_ids: Collection[str],
) -> Check | Rejected:
    """Re-check a model-chosen check before anything runs: tool set, argument schema, meaning."""
    data: object = raw.model_dump(mode="python") if isinstance(raw, BaseModel) else raw
    tool = data.get("tool") if isinstance(data, Mapping) else None
    if tool not in ALLOWED_TOOLS:
        return Rejected(code="tool_not_allowed", detail=str(tool)[:60])
    try:
        check: Check = _CHECK.validate_python(data)
    except ValidationError:
        return Rejected(code="invalid_args", detail=str(tool))
    issues: list[HypothesisIssue] = validate_hypothesis_check(
        check, metric_keys, known_evidence_ids
    )
    if issues:
        first = issues[0]
        return Rejected(code=first.code, detail=first.detail[:120])
    return check


def args_hash(check: Check) -> str:
    """Stable hash of the arguments: the audit trail keeps this instead of the arguments."""
    payload = json.dumps(check.args.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def actuals_outcome(
    value: Decimal | None, unit: str | None, gap_mwh: Decimal | None
) -> HypothesisOutcome:
    """What a queried actual means for a hypothesis, by rule.

    Only energy figures can be held against the gap (same unit): zero means the thing did not
    happen (refuted); at least the whole gap means it is large enough to account for it
    (supported); anything between leaves it open. Other units cannot be compared with the gap.
    """
    if value is None:
        return HypothesisOutcome.NO_EVIDENCE
    if (unit or "").strip().lower() not in _ENERGY_UNITS:
        return HypothesisOutcome.UNCERTAIN
    if value == 0:
        return HypothesisOutcome.REFUTED
    if gap_mwh is not None and gap_mwh > 0 and abs(value) >= gap_mwh:
        return HypothesisOutcome.SUPPORTED
    return HypothesisOutcome.UNCERTAIN


def found_outcome(found: bool) -> HypothesisOutcome:
    """A clause lookup shows the text exists, not that it caused anything: never `supported`."""
    return HypothesisOutcome.UNCERTAIN if found else HypothesisOutcome.NO_EVIDENCE


def is_unexplained(
    residual_ratio: Decimal | None,
    threshold: Decimal | None,
    outcomes: Iterable[HypothesisOutcome],
) -> bool:
    """03 §4.7: the residual is over the threshold, or no hypothesis was supported."""
    over = residual_ratio is not None and threshold is not None and residual_ratio > threshold
    return over or not any(o == HypothesisOutcome.SUPPORTED for o in outcomes)
