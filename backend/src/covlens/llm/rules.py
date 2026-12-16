"""Payload builder and code checks for rule extraction (03 §4.5, E-03).

The model copies a quote and a reference value out of the evidence bundle; code decides
whether the copy is faithful. Nothing here raises on a bad draft: failures come back as a
list of error codes so the caller can retry with feedback or escalate.
"""

import json
import re
from collections.abc import Collection, Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from covlens.llm.backend import LlmPayload
from covlens.llm.prep import MAX_DEFINITION_CHARS, MetricInfo, clip
from covlens.llm.schemas import RuleDraft
from covlens.llm.translation_check import NUM, canon, dates_with_spans

MAX_EVIDENCE_ITEMS = 8  # a rule rests on a few clauses; more only dilutes the prompt
MAX_EVIDENCE_CHARS = 1500  # same cap as one clause in prep (Q-04: excerpts, never whole documents)
MAX_FEEDBACK_ITEMS = 5
MAX_FEEDBACK_CHARS = 300
MAX_DEFINED_TERMS = 20

RuleErrorCode = Literal[
    "unknown_evidence_id",
    "quote_not_in_evidence",
    "threshold_not_in_quote",
    "unknown_formula",
    "unknown_metric",
    "unknown_input_ref",
    "missing_ambiguity_note",
]


class RuleValidationError(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: RuleErrorCode
    field: str
    # Short fragment (the offending id, number or key), never the whole quote or clause.
    detail: str = ""


class SlotInfo(BaseModel):
    """Slot definition from the project config (04 §4)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slot_key: str
    clause_type: str
    expected_metric: str | None = None
    expected_formula: str | None = None
    query: str = ""


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str
    text: str
    # Clause number or document label as written, e.g. "SC4"; helps the model cite.
    label: str = ""


def _dump(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=None)


def build_extract_rule_payload(
    slot: SlotInfo,
    evidence_bundle: Sequence[EvidenceItem],
    defined_terms: Mapping[str, str] | None = None,
    prior_feedback: Sequence[str] = (),
    validation_errors: Sequence[RuleValidationError] = (),
    *,
    metrics: Sequence[MetricInfo] = (),
    formula_ids: Collection[str] = (),
) -> LlmPayload:
    """Fixed context first (cacheable), the evidence bundle last (03 §6).

    Only excerpts are sent; the code check later runs against the full stored text, so a
    quote that runs past a cut is rejected rather than silently accepted.
    """
    fixed = (
        "slot:\n"
        + _dump(slot.model_dump(mode="json"))
        + "\nmetrics (use these keys only):\n"
        + _dump([{"key": m.key, "name_ko": m.name_ko, "unit": m.unit} for m in metrics])
        + "\nformula_ids (use one of these or null):\n"
        + _dump(sorted(formula_ids))
    )
    evidence = [
        {"evidence_id": e.evidence_id, "label": e.label, "text": clip(e.text, MAX_EVIDENCE_CHARS)}
        for e in evidence_bundle[:MAX_EVIDENCE_ITEMS]
    ]
    terms = {
        term: clip(definition, MAX_DEFINITION_CHARS)
        for term, definition in list((defined_terms or {}).items())[:MAX_DEFINED_TERMS]
    }
    body: dict[str, object] = {"evidence": evidence, "defined_terms": terms}
    if prior_feedback:
        body["prior_feedback"] = [
            clip(f, MAX_FEEDBACK_CHARS) for f in list(prior_feedback)[:MAX_FEEDBACK_ITEMS]
        ]
    if validation_errors:
        body["validation_errors"] = [e.model_dump(mode="json") for e in validation_errors]
    return LlmPayload(input=_dump(body), fixed_context=fixed)


def build_compare_interpretations_payload(
    slot: SlotInfo,
    evidence_bundle: Sequence[EvidenceItem],
    defined_terms: Mapping[str, str] | None = None,
    prior_feedback: Sequence[str] = (),
    *,
    metrics: Sequence[MetricInfo] = (),
    formula_ids: Collection[str] = (),
) -> LlmPayload:
    """Same bundle as extraction; the task lists the readings instead of choosing one."""
    return build_extract_rule_payload(
        slot,
        evidence_bundle,
        defined_terms,
        prior_feedback,
        metrics=metrics,
        formula_ids=formula_ids,
    )


def _squash_ws(text: str) -> str:
    return " ".join(text.split())


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_NUMERIC_VALUE = re.compile(rf"\s*({NUM})\s*%?\s*")


def _value_in_quote(value: str, quote: str) -> bool:
    """A number matches regardless of thousands/decimal style (`1.400` = `1,400`)."""
    numeric = _NUMERIC_VALUE.fullmatch(value)
    if numeric:
        wanted = canon(numeric[1])
        return any(canon(tok) == wanted for tok in re.findall(NUM, quote))
    if _ISO_DATE.fullmatch(value.strip()):
        return any(d.isoformat() == value.strip() for d, _, _ in dates_with_spans(quote))
    # Numbers written in words ("doce meses"): only a literal copy counts.
    return _squash_ws(value).casefold() in _squash_ws(quote).casefold()


def _formula_known(formula_id: str, known: Collection[str]) -> bool:
    return formula_id in known or re.sub(r"\.v\d+$", "", formula_id) in known


def validate_rule_draft(
    draft: RuleDraft,
    evidence_text_by_id: Mapping[str, str],
    formula_registry: Collection[str],
    metric_keys: Collection[str],
) -> list[RuleValidationError]:
    """Code checks of 03 §4.5. An empty list means the draft passed."""
    errors: list[RuleValidationError] = []

    unknown = [i for i in draft.evidence_ids if i not in evidence_text_by_id]
    errors += [
        RuleValidationError(code="unknown_evidence_id", field="evidence_ids", detail=i)
        for i in unknown
    ]
    cited = [evidence_text_by_id[i] for i in draft.evidence_ids if i in evidence_text_by_id]

    quote = _squash_ws(draft.quote)
    quote_ok = bool(cited) and bool(quote) and any(quote in _squash_ws(t) for t in cited)
    if cited and not quote_ok:
        errors.append(RuleValidationError(code="quote_not_in_evidence", field="quote"))
    # Numbers are only judged against a quote that is really in the evidence.
    if quote_ok:
        for name, value in (
            ("threshold.value", draft.threshold.value),
            ("threshold.upper", draft.threshold.upper),
        ):
            if value is not None and not _value_in_quote(value, draft.quote):
                errors.append(
                    RuleValidationError(code="threshold_not_in_quote", field=name, detail=value)
                )

    if draft.formula_id is not None and not _formula_known(draft.formula_id, formula_registry):
        errors.append(
            RuleValidationError(code="unknown_formula", field="formula_id", detail=draft.formula_id)
        )

    keys = set(metric_keys)
    if draft.metric not in keys:
        errors.append(
            RuleValidationError(code="unknown_metric", field="metric", detail=draft.metric)
        )
    errors += [
        RuleValidationError(code="unknown_input_ref", field="input_refs", detail=r)
        for r in draft.input_refs
        if r not in keys
    ]

    if draft.ambiguous and not draft.ambiguity_note.strip():
        errors.append(RuleValidationError(code="missing_ambiguity_note", field="ambiguity_note"))
    return errors
