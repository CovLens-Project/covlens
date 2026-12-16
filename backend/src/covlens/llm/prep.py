"""Payload builders and output checks for the preparation-stage tasks (03 §4.2, §4.3).

Q-04: only clause-sized excerpts and row labels leave the process. Every builder caps what it
sends, so a whole document or a sheet of model values cannot reach the prompt by accident.
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from covlens.llm.backend import LlmPayload
from covlens.llm.glossary import load_glossary
from covlens.llm.schemas import ClauseLabels, ClauseTranslations, MappingProposals, XrefCheck

BATCH_SIZE = 20  # 03 §4.2: classification and translation go 20 clauses at a time
MAX_CLAUSE_CHARS = 1500  # excerpt cap per clause; a clause longer than this is cut and marked
MAX_XREF_CHARS = 600
MAX_ROW_LABELS = 300
MAX_LABEL_CHARS = 120
MAX_DEFINITION_CHARS = 200
TRUNCATION_MARK = " [...]"


class ClauseText(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    clause_id: str
    text: str


class XrefInput(BaseModel):
    """One reference to verify: the sentence that cites, and the clause it points to."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ref_id: str
    ref_label: str  # as written, e.g. "cláusula 10.1(k)"
    citing_text: str
    target_clause_id: str
    target_text: str


@dataclass(frozen=True)
class MetricInfo:
    key: str
    name_ko: str
    unit: str
    synonyms: tuple[str, ...] = ()


def clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - len(TRUNCATION_MARK)] + TRUNCATION_MARK


def batches[T](items: Sequence[T], size: int = BATCH_SIZE) -> list[list[T]]:
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def _dump(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=None)


def _clause_rows(clauses: Iterable[ClauseText]) -> list[dict[str, str]]:
    return [{"clause_id": c.clause_id, "text": clip(c.text, MAX_CLAUSE_CHARS)} for c in clauses]


def build_classify_payloads(
    clauses: Sequence[ClauseText], type_descriptions: dict[str, str]
) -> list[LlmPayload]:
    """One payload per 20 clauses. `type_descriptions` is key -> Korean name (clause_types.yaml)."""
    fixed = "clause types (use these keys only):\n" + _dump(type_descriptions)
    return [
        LlmPayload(input=_dump({"clauses": _clause_rows(group)}), fixed_context=fixed)
        for group in batches(clauses)
    ]


def build_xref_payload(refs: Sequence[XrefInput]) -> LlmPayload:
    if len(refs) > BATCH_SIZE:
        raise ValueError(f"check_xref takes at most {BATCH_SIZE} references per call")
    rows = [
        {
            "ref_id": r.ref_id,
            "ref_label": clip(r.ref_label, MAX_LABEL_CHARS),
            "citing_text": clip(r.citing_text, MAX_XREF_CHARS),
            "target_clause_id": r.target_clause_id,
            "target_text": clip(r.target_text, MAX_XREF_CHARS),
        }
        for r in refs
    ]
    return LlmPayload(input=_dump({"references": rows}))


def build_translate_payloads(
    clauses: Sequence[ClauseText],
    *,
    lang: str,
    project_code: str,
    defined_terms: dict[str, str] | None = None,
) -> list[LlmPayload]:
    """Glossary goes into the cacheable prefix; defined terms only when the batch uses them."""
    glossary = load_glossary().entries_for(project_code, lang)
    fixed = (
        "fixed_terms (use exactly this Korean rendering):\n"
        + _dump([{"term": e.term, "ko": e.ko} for e in glossary if e.status == "confirmed"])
        + "\nrecommended_terms (unconfirmed; prefer, but a better practice term is allowed):\n"
        + _dump([{"term": e.term, "ko": e.ko} for e in glossary if e.status == "draft"])
    )
    defined = defined_terms or {}
    payloads = []
    for group in batches(clauses):
        text = " ".join(c.text for c in group).lower()
        used = {
            term: clip(definition, MAX_DEFINITION_CHARS)
            for term, definition in defined.items()
            if term.lower() in text
        }
        payloads.append(
            LlmPayload(
                input=_dump(
                    {"source_language": lang, "defined_terms": used, "clauses": _clause_rows(group)}
                ),
                fixed_context=fixed,
            )
        )
    return payloads


def build_mapping_payload(metrics: Sequence[MetricInfo], row_labels: Sequence[str]) -> LlmPayload:
    """Row labels only: no cell values, no formulas, no sheet data (Q-04)."""
    if len(row_labels) > MAX_ROW_LABELS:
        raise ValueError(f"propose_mapping takes at most {MAX_ROW_LABELS} row labels")
    fixed = "metrics:\n" + _dump(
        [
            {"key": m.key, "name_ko": m.name_ko, "unit": m.unit, "synonyms": list(m.synonyms)}
            for m in metrics
        ]
    )
    rows = [
        {"index": i, "label": clip(label, MAX_LABEL_CHARS)} for i, label in enumerate(row_labels)
    ]
    return LlmPayload(input=_dump({"rows": rows}), fixed_context=fixed)


def unknown_clause_ids(output: ClauseLabels | ClauseTranslations, sent: Iterable[str]) -> list[str]:
    """IDs in the answer that were not sent. A caller treats these as an invalid answer."""
    allowed = set(sent)
    ids = (
        [x.clause_id for x in output.labels]
        if isinstance(output, ClauseLabels)
        else [x.clause_id for x in output.translations]
    )
    return [i for i in ids if i not in allowed]


def unknown_ref_ids(output: XrefCheck, sent: Iterable[str]) -> list[str]:
    allowed = set(sent)
    return [c.ref_id for c in output.checks if c.ref_id not in allowed]


def invalid_mapping_choices(
    output: MappingProposals, metric_keys: Iterable[str], row_count: int
) -> list[str]:
    """Metric keys or row indexes the model made up; the proposal is dropped, not repaired."""
    keys = set(metric_keys)
    bad = []
    for p in output.proposals:
        if p.metric_key not in keys:
            bad.append(f"metric:{p.metric_key}")
        elif p.row_index is not None and not 0 <= p.row_index < row_count:
            bad.append(f"row:{p.row_index}")
    return bad
