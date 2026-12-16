"""Per-version handling of the financial model for `map_model` (03 §4.3)."""

import logging
import uuid
from typing import Literal

import anyio.to_thread
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from covlens.db.models import CellMapping, DocumentVersion, ModelCell, Project
from covlens.domain.config import Metric, load_project
from covlens.ingest.model import CellRecord, read_workbook, save_model_cells
from covlens.ingest.model_mapping import (
    Candidate,
    MappingError,
    check_definition,
    propose_candidates,
    save_proposed_mapping,
)
from covlens.ingest.pipeline import PipelineDeps
from covlens.llm import LlmContext, LlmError, call
from covlens.llm.prep import (
    MAX_ROW_LABELS,
    MetricInfo,
    build_mapping_payload,
    invalid_mapping_choices,
)
from covlens.llm.schemas import MappingProposals

logger = logging.getLogger(__name__)

APPROVED_STATUSES = ("approved", "run_approved")


class MappingWarning(BaseModel):
    code: str
    detail: str = ""  # metric key, sheet!cell: never a cell value


class ModelVersionResult(BaseModel):
    outcome: Literal["work", "reuse"]
    proposed: int
    reused_mappings: int
    warnings: list[MappingWarning] = []


def _record(row: ModelCell) -> CellRecord:
    return CellRecord(
        sheet=row.sheet, cell=row.cell, row_label=row.row_label, value_num=row.value_num,
        value_text=row.value_text, formula=row.formula, unit=row.unit,
    )  # fmt: skip


def _map_sync(
    session: Session, project: Project, version_id: uuid.UUID
) -> tuple[list[MappingWarning], int, int, list[Metric]]:
    """Candidates, approved reuse and proposals. Returns metrics that still have no candidate."""
    config = load_project(project.config_key)
    cells = list(
        session.scalars(select(ModelCell).where(ModelCell.document_version_id == version_id))
    )
    records = {c.id: _record(c) for c in cells}
    approved_metrics = set(
        session.scalars(
            select(CellMapping.metric).where(
                CellMapping.project_id == project.id,
                CellMapping.status.in_(APPROVED_STATUSES),
                CellMapping.model_cell_id.in_(list(records)),
            )
        )
    )
    candidates = propose_candidates(session, project.code, version_id)
    warnings: list[MappingWarning] = []
    proposed = reused = 0
    unmatched: list[Metric] = []
    by_key = {m.key: m for m in config.metrics}
    for key, found in candidates.items():
        if key in approved_metrics:
            reused += 1
            continue
        if not found:
            unmatched.append(by_key[key])
            continue
        best: Candidate = found[0]
        cell = next(c for c in cells if (c.sheet, c.cell) == (best.sheet, best.cell))
        mapping = save_proposed_mapping(session, project.code, key, cell.id)
        proposed += 1
        reused += int(best.reused)
        if mapping.definition_note and "unit_mismatch" in mapping.definition_note:
            warnings.append(MappingWarning(code="unit_mismatch", detail=f"{key}"))
        check = check_definition(by_key[key], records[cell.id], list(records.values()))
        warnings += [
            MappingWarning(code=w, detail=f"{key}@{best.sheet}!{best.cell}") for w in check.warnings
        ]
    return warnings, proposed, reused, unmatched


async def map_model_version(
    session: AsyncSession,
    deps: PipelineDeps,
    version: DocumentVersion,
    project: Project,
    *,
    run_id: uuid.UUID | None = None,
    node: str = "map_model",
) -> ModelVersionResult:
    version_id = version.id
    warnings: list[MappingWarning] = []
    existing = int(
        await session.scalar(
            select(func.count())
            .select_from(ModelCell)
            .where(ModelCell.document_version_id == version_id)
        )
        or 0
    )
    outcome: Literal["work", "reuse"] = "reuse"
    if not existing:
        data = await anyio.to_thread.run_sync(deps.need_storage().read_bytes, version.s3_key)
        read = await anyio.to_thread.run_sync(read_workbook, data)
        await session.run_sync(lambda s: save_model_cells(s, version_id, read.cells))
        warnings += [
            MappingWarning(code=w.code, detail=f"{w.sheet}!{w.cell}") for w in read.warnings
        ]
        outcome = "work"

    found, proposed, reused, unmatched = await session.run_sync(
        lambda s: _map_sync(s, project, version_id)
    )
    warnings += found
    if unmatched:
        extra, added = await _propose_with_llm(
            session, deps.llm_context(run_id, node), project, version_id, unmatched
        )
        warnings += extra
        proposed += added
    return ModelVersionResult(
        outcome=outcome, proposed=proposed, reused_mappings=reused, warnings=warnings
    )


async def _propose_with_llm(
    session: AsyncSession,
    ctx: LlmContext,
    project: Project,
    version_id: uuid.UUID,
    metrics: list[Metric],
) -> tuple[list[MappingWarning], int]:
    """Only row labels leave the process (Q-04). Only metrics with no code candidate are asked."""
    cells = list(
        await session.scalars(select(ModelCell).where(ModelCell.document_version_id == version_id))
    )
    labels = sorted({c.row_label for c in cells if c.row_label})[:MAX_ROW_LABELS]
    if not labels:
        return [], 0
    infos = [
        MetricInfo(key=m.key, name_ko=m.name_ko, unit=m.unit, synonyms=tuple(m.label_synonyms))
        for m in metrics
    ]
    try:
        answer = await call("propose_mapping", build_mapping_payload(infos, labels), ctx=ctx)
    except LlmError:
        return [MappingWarning(code="propose_mapping_failed")], 0
    if not isinstance(answer, MappingProposals):
        raise TypeError(f"propose_mapping returned {type(answer).__name__}")
    if invalid_mapping_choices(answer, [m.key for m in metrics], len(labels)):
        # A made-up key or row index spoils the whole answer; nothing is repaired (E-02).
        return [MappingWarning(code="propose_mapping_invalid")], 0
    warnings: list[MappingWarning] = []
    chosen: list[tuple[str, uuid.UUID]] = []
    for p in answer.proposals:
        if p.row_index is None:
            continue
        in_row = [c for c in cells if c.row_label == labels[p.row_index] and _has_value(c)]
        if len(in_row) != 1:
            # The answer names a row, not a cell; several period columns need a person.
            warnings.append(MappingWarning(code="mapping_row_ambiguous", detail=p.metric_key))
            continue
        chosen.append((p.metric_key, in_row[0].id))

    def save(sync: Session) -> int:
        count = 0
        for key, cell_id in chosen:
            try:
                save_proposed_mapping(sync, project.code, key, cell_id)
            except MappingError:
                warnings.append(MappingWarning(code="mapping_rejected", detail=key))
                continue
            count += 1
        return count

    return warnings, await session.run_sync(save)


def _has_value(cell: ModelCell) -> bool:
    return cell.value_num is not None or cell.formula is not None
