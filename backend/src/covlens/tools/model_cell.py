"""`get_model_cell(input_set_id, metric) -> CellValue` (03 §5, B-06).

Approved mappings yield a value. A proposed mapping yields its value too, marked
`pending_approval`, so the first run can judge on it (D-43 (1)). A rejected mapping and every
other case come back as an explicit availability status so compare can turn it into
MISSING_INPUT instead of guessing.
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project
from covlens.db.models.documents import CellMapping, Document, DocumentVersion, ModelCell
from covlens.db.models.review import REQUEST_REJECTED, ReviewRequest
from covlens.db.models.runs import Run, RunInput
from covlens.domain.config import load_project
from covlens.domain.types import DocumentRole, MappingStatus, ReviewRequestKind
from covlens.ingest.model import UNIT_DATE

APPROVED_STATUSES = ("approved", "run_approved")


class CellAvailability(StrEnum):
    OK = "ok"
    NO_MODEL_DOCUMENT = "no_model_document"
    NO_MAPPING = "no_mapping"
    NOT_APPROVED = "not_approved"
    NOT_NUMERIC_OR_DATE = "not_numeric_or_date"


class CellValue(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric: str
    availability: CellAvailability
    value: Decimal | dt.date | None = None
    unit: str | None = None
    sheet: str | None = None
    cell: str | None = None
    document_version_id: uuid.UUID | None = None
    version_label: str | None = None
    mapping_status: str | None = None
    definition_note: str | None = None
    # The value comes from a proposed mapping no one has approved yet.
    pending_approval: bool = False


class UnknownMetricError(ValueError):
    pass


def choose_mapping[M: CellMapping, C: ModelCell](
    rows: Sequence[tuple[M, C]], rejected: set[uuid.UUID | None]
) -> tuple[M, C] | None:
    """Rows are newest first: the newest approved mapping wins, then the newest proposed one
    that nobody rejected. Shared with the model assumption rules so both read the same cell."""
    usable = [r for r in rows if r[0].id not in rejected]
    approved = [r for r in usable if r[0].status in APPROVED_STATUSES]
    proposed = [r for r in usable if r[0].status == MappingStatus.PROPOSED.value]
    chosen = approved or proposed
    return chosen[0] if chosen else None


def get_model_cell(session: Session, input_set_id: uuid.UUID, metric: str) -> CellValue:
    run_ids = session.scalars(
        select(RunInput.run_id).where(RunInput.input_set_id == input_set_id).limit(1)
    ).all()
    if not run_ids:
        raise LookupError(f"unknown input set {input_set_id}")
    project = session.scalar(
        select(Project).join(Run, Run.project_id == Project.id).where(Run.id == run_ids[0])
    )
    if project is None:
        raise LookupError(f"run {run_ids[0]} has no project")
    if metric not in {m.key for m in load_project(project.code.lower()).metrics}:
        raise UnknownMetricError(f"unknown metric {metric!r} for {project.code}")

    version = session.execute(
        select(DocumentVersion)
        .join(RunInput, RunInput.document_version_id == DocumentVersion.id)
        .where(RunInput.input_set_id == input_set_id, RunInput.role == DocumentRole.MODEL.value)
        .order_by(RunInput.created_at)
    ).scalars().first()  # fmt: skip
    if version is None:
        return CellValue(metric=metric, availability=CellAvailability.NO_MODEL_DOCUMENT)
    # The run input role is authoritative, but never read a regulatory model by mistake.
    doc_role = session.scalar(select(Document.role).where(Document.id == version.document_id))
    if doc_role == DocumentRole.REGULATORY_MODEL.value:
        return CellValue(metric=metric, availability=CellAvailability.NO_MODEL_DOCUMENT)

    rows = session.execute(
        select(CellMapping, ModelCell)
        .join(ModelCell, ModelCell.id == CellMapping.model_cell_id)
        .where(
            CellMapping.project_id == project.id,
            CellMapping.metric == metric,
            ModelCell.document_version_id == version.id,
        )
        .order_by(CellMapping.created_at.desc())
    ).all()
    if not rows:
        return CellValue(
            metric=metric, availability=CellAvailability.NO_MAPPING,
            document_version_id=version.id, version_label=version.version_label,
        )  # fmt: skip
    rejected = set(
        session.scalars(
            select(ReviewRequest.target_id).where(
                ReviewRequest.kind == ReviewRequestKind.MAPPING.value,
                ReviewRequest.status == REQUEST_REJECTED,
                ReviewRequest.target_id.in_([r[0].id for r in rows]),
            )
        )
    )
    picked = choose_mapping(rows, rejected)
    if picked is None:
        return CellValue(
            metric=metric, availability=CellAvailability.NOT_APPROVED,
            document_version_id=version.id, version_label=version.version_label,
            mapping_status=rows[0][0].status,
        )  # fmt: skip
    mapping, cell = picked

    value: Decimal | dt.date | None = None
    availability = CellAvailability.OK
    if cell.unit == UNIT_DATE and cell.value_text:
        value = dt.date.fromisoformat(cell.value_text)
    elif cell.value_num is not None:
        value = cell.value_num
    else:
        availability = CellAvailability.NOT_NUMERIC_OR_DATE
    return CellValue(
        metric=metric, availability=availability, value=value, unit=cell.unit,
        sheet=cell.sheet, cell=cell.cell, document_version_id=version.id,
        version_label=version.version_label, mapping_status=mapping.status,
        definition_note=mapping.definition_note,
        pending_approval=mapping.status not in APPROVED_STATUSES,
    )  # fmt: skip
