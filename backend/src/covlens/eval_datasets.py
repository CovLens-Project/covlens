"""Loader and validator for the evaluation answer sets in `backend/eval/datasets/` (10 §2, E-06).

Answer files hold environment-independent evidence references, never evidence UUIDs, because
`clause_evidence_id` changes per environment. The runner (E-05/E-07) maps a reference to the real
evidence id after indexing. Original text is not in the repository (C-04), so quotes stay short.
"""

import datetime as dt
import re
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from covlens.domain.config import load_clause_types, load_project
from covlens.domain.reason_codes import ReasonCode
from covlens.domain.types import EvidenceKind, Verdict
from covlens.ingest.clauses import normalize_clause_no

DATASETS_DIR = Path(__file__).resolve().parents[2] / "eval" / "datasets"
BACKEND_DIR = DATASETS_DIR.parents[1]
FORMAT_VERSION = 1
MAX_QUOTE_CHARS = 200  # 10 §2: references and short quotes only
SET_FILES = (
    "retrieval.yaml",
    "labels.yaml",
    "rules.yaml",
    "xref.yaml",
    "explain.yaml",
    "drafts.yaml",
    "e2e/cases.yaml",
)
MINIMUM_SET = {"retrieval": 15, "rules": 8}  # 10 §7 smallest set
PROJECT_CODES = ("vl", "at")

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
# Real documents are VL-10 / AT-01; the mock approval and notice PDFs carry their own
# reference numbers (VL-AO-2025-02, VL-NOT-2025-03).
DOC_CODE = re.compile(r"(?:(?:VL|AT)-\d{2}|VL-[A-Z]{2,3}-\d{4}-\d{2})")
_DOC_ROLES = {
    "contract",
    "license",
    "model",
    "regulatory_model",
    "actuals",
    "approval",
    "notice",
    "signed_terms",
    "reference",
}


def _normalize_key(clause: str) -> str:
    """A definition key `<parent>:<term>` (D-30) keeps its term; the parent is normalized."""
    parent, sep, term = clause.partition(":")
    return normalize_clause_no(parent) + sep + term


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceRef(_Strict):
    """`doc` is a dataset document code (VL-10) or a document role; `clause` is normalized."""

    doc: str
    version: str | None = None
    clause: str | None = None
    cell: str | None = None  # model cell such as Assumptions!C8, instead of a clause
    quote: str | None = Field(default=None, max_length=MAX_QUOTE_CHARS)

    @field_validator("doc")
    @classmethod
    def _doc_known(cls, value: str) -> str:
        if not (DOC_CODE.fullmatch(value) or value in _DOC_ROLES):
            raise ValueError(f"doc {value!r} is neither a dataset code nor a document role")
        return value

    @model_validator(mode="after")
    def _one_locator(self) -> Self:
        if (self.clause is None) == (self.cell is None):
            raise ValueError("exactly one of clause and cell is required")
        if self.clause is not None and _normalize_key(self.clause) != self.clause:
            raise ValueError(f"clause {self.clause!r} is not normalized")
        return self


class ChangeEntry(_Strict):
    date: dt.date
    reason: str


class Meta(_Strict):
    format_version: int
    source_principle: str
    changelog: list[ChangeEntry] = Field(min_length=1)

    @field_validator("format_version")
    @classmethod
    def _supported(cls, value: int) -> int:
        if value != FORMAT_VERSION:
            raise ValueError(f"unsupported format_version {value}")
        return value


class Item(_Strict):
    id: str
    verified: bool
    source: str = Field(min_length=1)
    notes: str = ""
    mock: bool = False


Lang = Literal["ko", "en", "es"]


class RetrievalItem(Item):
    query: str
    lang: Lang
    project: Literal["vl", "at"]
    slot_key: str | None = None
    kind: Literal["semantic", "exact"] = "semantic"
    demo: bool = False
    as_of: dt.date | None = None
    match: Literal["any", "all"] = "any"  # hit when any / every expected clause is in the top k
    # `<doc>@<version>` list that stands in for the versions intake would select (D-31).
    # Used only when `as_of` is empty; no scope and no as_of searches the whole project.
    scope: list[str] = []
    # Written before a fix and kept out of the gate metrics, to see whether the fix
    # generalizes (I-46). Scored apart as a reference value.
    holdout: bool = False
    expected: list[EvidenceRef] = Field(min_length=1)

    @field_validator("scope")
    @classmethod
    def _scope_format(cls, value: list[str]) -> list[str]:
        for entry in value:
            doc, sep, version = entry.partition("@")
            if not sep or not version or "@" in version or " " in entry:
                raise ValueError(f"scope entry {entry!r} must look like <doc>@<version>")
            if not (DOC_CODE.fullmatch(doc) or doc in _DOC_ROLES):
                raise ValueError(f"scope doc {doc!r} is neither a dataset code nor a role")
        if len(set(value)) != len(value):
            raise ValueError("duplicate scope entry")
        return value

    @model_validator(mode="after")
    def _scope_needs_no_date(self) -> Self:
        if self.scope and self.as_of is not None:
            raise ValueError("scope is used only when as_of is empty; set one of them")
        return self

    def scope_refs(self) -> list[EvidenceRef]:
        """Scope entries as references without a clause, for source lookup only."""
        out: list[EvidenceRef] = []
        for entry in self.scope:
            doc, _, version = entry.partition("@")
            out.append(
                EvidenceRef.model_construct(doc=doc, version=version, clause=None, cell=None)
            )
        return out


class LabelItem(Item):
    ref: EvidenceRef
    clause_type: str


class RuleExpectation(_Strict):
    metric: str
    comparison: str | None
    threshold: str | None
    formula_id: str | None = None
    ambiguous: bool = False


class RuleItem(Item):
    project: Literal["vl", "at"]
    slot_key: str
    expected: RuleExpectation
    evidence: list[EvidenceRef]
    demo: bool = False


class XrefItem(Item):
    project: Literal["vl", "at"]
    source_ref: EvidenceRef
    written_target: EvidenceRef
    expected: Literal["ok", "broken", "mismatch"]
    suggested_target: EvidenceRef | None = None
    corroboration: list[EvidenceRef] = []
    demo: bool = False


class ExplainItem(Item):
    case_id: str
    project: Literal["vl", "at"]
    target: str
    expected_verdict: Verdict | None = None
    expected_reason_codes: list[ReasonCode] = []
    allowed_hypotheses: list[str] = []
    must_be_no_evidence: list[str] = []
    cause_keys: list[str] = []


DraftViolation = Literal["no_evidence", "number_mismatch", "legal_conclusion", "missing_mock_mark"]


class BrokenDraft(_Strict):
    violation: DraftViolation
    sentence: str


class DraftItem(Item):
    case_id: str
    project: Literal["vl", "at"]
    verdict: Verdict
    required_numbers: list[str] = []
    required_evidence_kinds: list[EvidenceKind] = []
    required_clauses: list[EvidenceRef] = []
    forbidden_phrases: list[str] = []
    require_mock_mark: bool
    broken_drafts: list[BrokenDraft] = []


class E2EItem(Item):
    case_id: str
    fixture: str  # path under backend/, CASE JSON
    variant: str | None = None
    expected_verdict: Verdict | None = None
    expected_flags: list[str] = []
    expected_values: dict[str, str] = {}


class RetrievalSet(_Strict):
    meta: Meta
    items: list[RetrievalItem]


class LabelSet(_Strict):
    meta: Meta
    items: list[LabelItem]


class RuleSet(_Strict):
    meta: Meta
    items: list[RuleItem]


class XrefSet(_Strict):
    meta: Meta
    items: list[XrefItem]


class ExplainSet(_Strict):
    meta: Meta
    items: list[ExplainItem]


class DraftSet(_Strict):
    meta: Meta
    items: list[DraftItem]


class E2ESet(_Strict):
    meta: Meta
    items: list[E2EItem]


class EvalDatasets(_Strict):
    retrieval: RetrievalSet
    labels: LabelSet
    rules: RuleSet
    xref: XrefSet
    explain: ExplainSet
    drafts: DraftSet
    e2e: E2ESet

    def named_sets(self) -> dict[str, list[Item]]:
        return {
            "retrieval": list(self.retrieval.items),
            "labels": list(self.labels.items),
            "rules": list(self.rules.items),
            "xref": list(self.xref.items),
            "explain": list(self.explain.items),
            "drafts": list(self.drafts.items),
            "e2e": list(self.e2e.items),
        }


class DatasetError(ValueError):
    pass


def _read(root: Path, name: str) -> object:
    path = root / name
    if not path.is_file():
        raise DatasetError(f"missing answer set file: {name}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_all(root: Path | None = None) -> EvalDatasets:
    """Load the seven sets and run the cross checks. Raises on the first inconsistent file."""
    base = root or DATASETS_DIR
    datasets = EvalDatasets.model_validate(
        {
            "retrieval": _read(base, "retrieval.yaml"),
            "labels": _read(base, "labels.yaml"),
            "rules": _read(base, "rules.yaml"),
            "xref": _read(base, "xref.yaml"),
            "explain": _read(base, "explain.yaml"),
            "drafts": _read(base, "drafts.yaml"),
            "e2e": _read(base, "e2e/cases.yaml"),
        }
    )
    check_consistency(datasets)
    return datasets


def _refs(datasets: EvalDatasets) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    for r in datasets.retrieval.items:
        refs.extend(r.expected)
    refs.extend(label.ref for label in datasets.labels.items)
    for rule in datasets.rules.items:
        refs.extend(rule.evidence)
    for x in datasets.xref.items:
        refs.extend([x.source_ref, x.written_target, *x.corroboration])
        if x.suggested_target:
            refs.append(x.suggested_target)
    for d in datasets.drafts.items:
        refs.extend(d.required_clauses)
    return refs


def all_refs(datasets: EvalDatasets) -> list[EvidenceRef]:
    """Every evidence reference in the sets; the runner uses it to list missing sources."""
    return _refs(datasets)


def check_consistency(datasets: EvalDatasets) -> None:
    """Names used in the sets must exist in the domain configuration."""
    problems: list[str] = []
    clause_types = set(load_clause_types().keys)
    for label in datasets.labels.items:
        if label.clause_type not in clause_types:
            problems.append(f"{label.id}: unknown clause type {label.clause_type!r}")
    configs = {code: load_project(code) for code in PROJECT_CODES}
    for rule in datasets.rules.items:
        cfg = configs[rule.project]
        if rule.slot_key not in {s.slot_key for s in cfg.slots}:
            problems.append(f"{rule.id}: slot {rule.slot_key!r} not in project {rule.project}")
        # at.yaml slots name expected_metric values (termination_right_date, cod_change_limit)
        # that are missing from its metrics list, so both lists count as the project's metrics.
        known_metrics = {m.key for m in cfg.metrics} | {
            s.expected_metric for s in cfg.slots if s.expected_metric
        }
        if rule.expected.metric not in known_metrics:
            problems.append(f"{rule.id}: metric {rule.expected.metric!r} not in project config")
        fid = rule.expected.formula_id
        if fid is not None and fid not in cfg.formulas.values():
            problems.append(f"{rule.id}: formula {fid!r} not in project config")
    for item in datasets.retrieval.items:
        slots = {s.slot_key for s in configs[item.project].slots}
        if item.slot_key is not None and item.slot_key not in slots:
            problems.append(f"{item.id}: slot {item.slot_key!r} not in project {item.project}")
    for ex in datasets.explain.items:
        causes = {c.key for c in configs[ex.project].cause_dictionary}
        for key in ex.cause_keys:
            if key not in causes:
                problems.append(f"{ex.id}: cause key {key!r} not in the cause dictionary")
    for e2e in datasets.e2e.items:
        if not (BACKEND_DIR / e2e.fixture).is_file():
            problems.append(f"{e2e.id}: fixture {e2e.fixture!r} not found")
    for name, items in datasets.named_sets().items():
        ids = [i.id for i in items]
        if len(set(ids)) != len(ids):
            problems.append(f"{name}: duplicate item id")
    for ref in _refs(datasets):
        if ref.clause is not None and _UUID.search(ref.clause):
            problems.append(f"uuid in reference: {ref.clause}")
    if problems:
        raise DatasetError("; ".join(problems))


def summarize(datasets: EvalDatasets) -> dict[str, dict[str, int]]:
    """Per set: total items, verified items, mock items, and how far below the 10 §7 minimum."""
    out: dict[str, dict[str, int]] = {}
    for name, items in datasets.named_sets().items():
        verified = sum(1 for i in items if i.verified)
        short = max(MINIMUM_SET.get(name, 0) - len(items), 0)
        out[name] = {
            "items": len(items),
            "verified": verified,
            "unverified": len(items) - verified,
            "mock": sum(1 for i in items if i.mock),
            "below_minimum": short,
        }
    return out


def format_summary(datasets: EvalDatasets) -> str:
    lines = [f"{'set':<10}{'items':>6}{'verified':>10}{'unverified':>12}{'mock':>6}"]
    for name, row in summarize(datasets).items():
        lines.append(
            f"{name:<10}{row['items']:>6}{row['verified']:>10}{row['unverified']:>12}{row['mock']:>6}"
        )
    return "\n".join(lines)
