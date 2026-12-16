"""Metric dictionary candidates and definition check for model cells (03 §4.3, B-06).

No LLM here: Haiku `propose_mapping` (E-02) works on top of these candidates. Everything below is
deterministic string and reference comparison.
"""

import re
import uuid
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project
from covlens.db.models.documents import CellMapping, Document, DocumentVersion, ModelCell
from covlens.domain.config import Metric, load_project
from covlens.domain.types import DocumentRole
from covlens.ingest.model import (
    UNIT_DATE,
    UNIT_PERCENT,
    UNIT_RATIO,
    CellRecord,
    formula_references,
)

_NON_ALNUM = re.compile(r"[\W_]+", re.UNICODE)
# Unit-like words in metric keys ("availability_pct") that rows rarely repeat.
_GENERIC_KEY_TOKENS = {"pct", "ratio", "date", "mwh", "percent"}
_PERIOD_TEXT = re.compile(r"(?:FY|CY|\s|[-/]|(?:19|20)\d\d|[QH][1-4])+", re.I)
_YEAR = re.compile(r"(?:19|20)\d\d")
_SUBPERIOD = re.compile(r"[QH][1-4]", re.I)


class MappingError(ValueError):
    pass


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric: str
    sheet: str
    cell: str
    row_label: str
    score: float
    reason: str
    reused_mapping_id: uuid.UUID | None = None

    @property
    def reused(self) -> bool:
        return self.reused_mapping_id is not None


class DefinitionCheck(BaseModel):
    """`note` goes to cell_mappings.definition_note; `warnings` to the node's warnings."""

    model_config = ConfigDict(frozen=True)

    matches: bool | None  # None = could not be judged (never treated as a pass)
    note: str
    warnings: list[str]


def normalize(text: str) -> str:
    return _NON_ALNUM.sub(" ", text.casefold()).strip()


def _score(metric: Metric, label: str) -> tuple[float, str] | None:
    norm = normalize(label)
    if not norm:
        return None
    exact = [(1.0, "key", metric.key), (1.0, "name", metric.name_ko)]
    exact += [(0.9, "synonym", s) for s in metric.label_synonyms]
    for score, kind, term in exact:
        if normalize(term) == norm:
            return score, f"exact_{kind}"
    terms = [metric.key, metric.name_ko, *metric.label_synonyms]
    for term in terms:
        t = normalize(term)
        if len(t) >= 3 and (f" {t} " in f" {norm} " or f" {norm} " in f" {t} "):
            return 0.6, f"partial:{t}"
    tokens = [t for t in normalize(metric.key).split() if t not in _GENERIC_KEY_TOKENS]
    if tokens and all(t in norm.split() for t in tokens):
        return 0.5, f"key_tokens:{' '.join(tokens)}"
    return None


def build_candidates(
    cells: Sequence[CellRecord],
    metrics: Sequence[Metric],
    *,
    role: DocumentRole,
    approved_labels: Mapping[str, Mapping[str, uuid.UUID]] | None = None,
) -> dict[str, list[Candidate]]:
    """Candidates per metric key. `approved_labels[metric][normalized row label] -> mapping id`."""
    result: dict[str, list[Candidate]] = {m.key: [] for m in metrics}
    if role is DocumentRole.REGULATORY_MODEL:
        return result  # 03 §4.3: only an evidence source for formulas, never mapped
    approved = approved_labels or {}
    for metric in metrics:
        reuse = approved.get(metric.key, {})
        found: list[Candidate] = []
        for c in cells:
            has_value = c.value_num is not None or c.unit == UNIT_DATE or c.formula is not None
            if c.row_label is None or not has_value:
                continue
            scored = _score(metric, c.row_label)
            reused_id = reuse.get(normalize(c.row_label))
            if reused_id is not None:
                scored = (1.0, "approved_mapping")
            if scored is None:
                continue
            found.append(
                Candidate(
                    metric=metric.key,
                    sheet=c.sheet,
                    cell=c.cell,
                    row_label=c.row_label,
                    score=scored[0],
                    reason=scored[1],
                    reused_mapping_id=reused_id,
                )
            )
        found.sort(key=lambda x: (not x.reused, -x.score, x.sheet, len(x.cell), x.cell))
        result[metric.key] = found
    return result


def _period_of(cell: CellRecord, by_addr: Mapping[tuple[str, str], CellRecord]) -> str | None:
    """Period header (year / quarter / half) found above the cell in its column."""
    m = re.fullmatch(r"([A-Z]+)(\d+)", cell.cell)
    if m is None:
        return None
    col, row = m[1], int(m[2])
    for r in range(row - 1, 0, -1):
        head = by_addr.get((cell.sheet, f"{col}{r}"))
        if head is None:
            continue
        raw = (
            head.value_text
            if head.value_text is not None
            else (str(int(head.value_num)) if head.value_num is not None else None)
        )
        if raw is None or head.formula is not None:
            continue
        if _PERIOD_TEXT.fullmatch(raw.strip()):
            year = _YEAR.search(raw)
            sub = _SUBPERIOD.search(raw)
            return f"{year[0] if year else ''}{sub[0].upper() if sub else ''}" or None
    return None


def check_definition(
    metric: Metric, target: CellRecord, cells: Sequence[CellRecord]
) -> DefinitionCheck:
    """Compare unit and period axis of the target (one reference step deep) with the metric."""
    by_addr = {(c.sheet, c.cell): c for c in cells}
    notes: list[str] = []
    warnings: list[str] = []
    problems = False
    sources: list[CellRecord] = []
    if target.formula is not None:
        for sheet, addr in formula_references(target.formula, target.sheet):
            ref = by_addr.get((sheet, addr))
            if ref is not None:
                sources.append(ref)
    if target.value_num is None and target.value_text is None and target.formula is None:
        warnings.append("empty_value")

    units = {target.unit} if target.unit is not None else {s.unit for s in sources if s.unit}
    if target.unit is not None:
        for s in sources:
            if s.unit is not None and s.unit != target.unit:
                notes.append(f"unit_mismatch_in_reference:{s.sheet}!{s.cell}={s.unit}")
                problems = True
    unknown = False
    if not units:
        warnings.append("unit_unknown")
        notes.append("unverifiable:unit_unknown")
        unknown = True
    elif len(units) > 1:
        notes.append("unverifiable:conflicting_reference_units")
        unknown = True
    else:
        (unit,) = units
        if unit == metric.unit:
            notes.append(f"unit_match:{unit}")
        else:
            hint = ""
            if {unit, metric.unit} == {UNIT_PERCENT, UNIT_RATIO}:
                hint = ",scale_100x"
            notes.append(f"unit_mismatch:expected={metric.unit},found={unit}{hint}")
            problems = True

    target_period = _period_of(target, by_addr)
    for s in sources:
        src_period = _period_of(s, by_addr)
        if target_period and src_period and target_period != src_period:
            notes.append(f"period_axis_mismatch:target={target_period},source={src_period}")
            problems = True

    matches = False if problems else (None if unknown else True)
    return DefinitionCheck(matches=matches, note="; ".join(notes), warnings=warnings)


def _project(session: Session, project_code: str) -> Project:
    project = session.scalar(select(Project).where(Project.code == project_code.upper()))
    if project is None:
        raise MappingError(f"unknown project {project_code!r}")
    return project


def _version_cells(session: Session, document_version_id: uuid.UUID) -> list[ModelCell]:
    return list(
        session.scalars(
            select(ModelCell).where(ModelCell.document_version_id == document_version_id)
        )
    )


def _record(row: ModelCell) -> CellRecord:
    return CellRecord(
        sheet=row.sheet, cell=row.cell, row_label=row.row_label, value_num=row.value_num,
        value_text=row.value_text, formula=row.formula, unit=row.unit,
    )  # fmt: skip


def _role_of(session: Session, document_version_id: uuid.UUID) -> str:
    role = session.scalar(
        select(Document.role)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .where(DocumentVersion.id == document_version_id)
    )
    if role is None:
        raise MappingError(f"unknown document version {document_version_id}")
    return role


def propose_candidates(
    session: Session, project_code: str, document_version_id: uuid.UUID
) -> dict[str, list[Candidate]]:
    """Candidates for one stored model version, flagging rows an approved mapping already used."""
    project = _project(session, project_code)
    config = load_project(project_code.lower())
    role = DocumentRole(_role_of(session, document_version_id))
    approved: dict[str, dict[str, uuid.UUID]] = {}
    rows = session.execute(
        select(CellMapping, ModelCell)
        .join(ModelCell, ModelCell.id == CellMapping.model_cell_id)
        .where(CellMapping.project_id == project.id, CellMapping.status == "approved")
        .order_by(CellMapping.created_at)
    )
    for mapping, cell in rows:
        if cell.row_label:
            approved.setdefault(mapping.metric, {})[normalize(cell.row_label)] = mapping.id
    cells = [_record(r) for r in _version_cells(session, document_version_id)]
    return build_candidates(cells, config.metrics, role=role, approved_labels=approved)


def save_proposed_mapping(
    session: Session, project_code: str, metric_key: str, model_cell_id: uuid.UUID
) -> CellMapping:
    """Write a `proposed` mapping with its definition note. Idempotent per (project, metric, cell).

    An existing approved mapping for the same cell is returned unchanged.
    """
    project = _project(session, project_code)
    config = load_project(project_code.lower())
    metric = next((m for m in config.metrics if m.key == metric_key), None)
    if metric is None:
        raise MappingError(f"unknown metric {metric_key!r} for {project_code}")
    cell = session.get(ModelCell, model_cell_id)
    if cell is None:
        raise MappingError(f"unknown model cell {model_cell_id}")
    if _role_of(session, cell.document_version_id) == DocumentRole.REGULATORY_MODEL:
        raise MappingError("regulatory_model cells are not mapped (03 §4.3)")
    existing = session.scalar(
        select(CellMapping).where(
            CellMapping.project_id == project.id,
            CellMapping.metric == metric_key,
            CellMapping.model_cell_id == model_cell_id,
        )
    )
    if existing is not None and existing.status != "proposed":
        return existing
    check = check_definition(
        metric,
        _record(cell),
        [_record(r) for r in _version_cells(session, cell.document_version_id)],
    )
    if existing is None:
        existing = CellMapping(
            project_id=project.id, metric=metric_key, model_cell_id=model_cell_id,
            status="proposed",
        )  # fmt: skip
        session.add(existing)
    existing.definition_note = check.note
    session.flush()
    return existing
