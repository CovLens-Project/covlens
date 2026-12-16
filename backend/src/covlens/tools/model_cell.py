"""`get_model_cell(input_set_id, metric) -> CellValue` (03 §5, B-06).

Only approved mappings yield a value. Everything else comes back as an explicit availability
status so compare can turn it into MISSING_INPUT instead of guessing.
"""

import datetime as dt
import uuid
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project
from covlens.db.models.documents import CellMapping, Document, DocumentVersion, ModelCell
from covlens.db.models.runs import Run, RunInput
from covlens.domain.config import load_project
from covlens.domain.types import DocumentRole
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


class UnknownMetricError(ValueError):
    pass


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
    approved = [r for r in rows if r[0].status in APPROVED_STATUSES]
    if not approved:
        return CellValue(
            metric=metric, availability=CellAvailability.NOT_APPROVED,
            document_version_id=version.id, version_label=version.version_label,
            mapping_status=rows[0][0].status,
        )  # fmt: skip
    # Prefer a durable approval over a run-scoped one, then the newest.
    approved.sort(key=lambda r: r[0].status != "approved")
    mapping, cell = approved[0]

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
    )  # fmt: skip
