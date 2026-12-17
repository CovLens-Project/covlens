from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from covlens.domain.types import DocumentRole, EvidenceKind, TranslationStatus


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HealthResponse(ApiModel):
    status: str
    version: str


class ListResponse[T](ApiModel):
    items: list[T]
    total: int


class ErrorBody(ApiModel):
    code: str
    message: str
    details: dict[str, object] = Field(default_factory=dict)


class ErrorResponse(ApiModel):
    error: ErrorBody


class Period(ApiModel):
    start: date
    end: date
    tz: str = "UTC"


class Quantity(ApiModel):
    value: float
    unit: str


class ProjectRef(ApiModel):
    id: str
    code: str
    name: str


# Evidence items (05 §1). `kind` is the discriminator.
class CrossReferenceNote(ApiModel):
    written: str  # the reference as the clause writes it
    suggested: str  # the same wording with the number its peers use


class ClauseEvidence(ApiModel):
    kind: Literal[EvidenceKind.CLAUSE]
    evidence_id: str
    document_title: str
    version_label: str
    clause_no: str
    page: int | None = None
    excerpt: str
    translation_ko: str | None = None
    translation_status: TranslationStatus
    source_url: str | None = None
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    # Only for redistributable documents (C-04); short-lived signed URL.
    page_image_url: str | None = None
    # Set on a cross-reference check row (D-56): what the clause cites and what to check it against.
    cross_references: list[CrossReferenceNote] | None = None


class DocumentEvidence(ApiModel):
    kind: Literal[EvidenceKind.DOCUMENT]
    evidence_id: str
    document_title: str
    role: DocumentRole
    is_mock: bool


class ModelCellEvidence(ApiModel):
    kind: Literal[EvidenceKind.MODEL_CELL]
    evidence_id: str
    sheet: str
    cell: str
    value: float | str | None
    model_version: str | None = None
    is_mock: bool


class ActualRowEvidence(ApiModel):
    kind: Literal[EvidenceKind.ACTUAL_ROW]
    evidence_id: str
    document_title: str
    row: int
    is_mock: bool


class CalcEvidence(ApiModel):
    kind: Literal[EvidenceKind.CALC]
    evidence_id: str
    formula_id: str
    result: float


Evidence = Annotated[
    ClauseEvidence | DocumentEvidence | ModelCellEvidence | ActualRowEvidence | CalcEvidence,
    Field(discriminator="kind"),
]
