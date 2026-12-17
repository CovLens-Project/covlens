from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel
from covlens.domain.types import (
    ClauseRefKind,
    DocumentRole,
    IngestStatus,
    TranslationStatus,
)

MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 05 §3


class UploadRequest(ApiModel):
    project_id: UUID
    filename: str = Field(min_length=1)
    # The upper bound is checked in the route so it answers 413, not 422 (I-17).
    size: int = Field(ge=1)
    mime: str


class UploadResponse(ApiModel):
    upload_id: UUID
    url: str
    headers: dict[str, str]
    expires_at: datetime


class DocumentRegisterRequest(ApiModel):
    upload_id: UUID
    document_id: UUID | None = None
    role: DocumentRole
    folder: str
    title: str = Field(min_length=1)
    version_label: str
    valid_from: date | None = None
    valid_to: date | None = None
    language: str
    is_mock: bool
    redistributable: bool
    note: str | None = None


class DocumentVersionOut(ApiModel):
    id: UUID
    document_id: UUID
    version_label: str
    valid_from: date | None
    valid_to: date | None
    language: str
    is_mock: bool
    redistributable: bool
    sha256: str
    size: int
    mime: str
    ingest_status: IngestStatus
    text_extractable: bool
    note: str | None = None
    created_at: datetime


class DocumentOut(ApiModel):
    id: UUID
    project_id: UUID
    role: DocumentRole
    folder: str
    title: str
    source_url: str | None = None
    is_mock: bool
    latest_version: DocumentVersionOut | None = None


class IngestFailure(ApiModel):
    version_id: UUID
    message: str
    attempts: int


class DocumentDetail(DocumentOut):
    versions: list[DocumentVersionOut]
    ingest_failures: list[IngestFailure] = Field(default_factory=list)


class Translation(ApiModel):
    status: TranslationStatus
    text_ko: str | None = None
    check_notes: list[str] = Field(default_factory=list)


class ClauseRefOut(ApiModel):
    to_clause_no: str
    kind: ClauseRefKind
    broken: bool
    mismatch: bool
    suggested_target: str | None = None
    check_note: str | None = None


class ClauseOut(ApiModel):
    id: UUID
    evidence_id: str
    clause_no: str
    heading: str | None = None
    excerpt: str
    language: str
    page_from: int | None = None
    page_to: int | None = None
    labels: list[str] = Field(default_factory=list)
    refs: list[ClauseRefOut] = Field(default_factory=list)
    needs_source_check: bool
    translation: Translation


class PageImageResponse(ApiModel):
    page: int
    page_image_url: str
    expires_at: datetime
    bboxes: list[list[float]] = Field(default_factory=list)


class DocumentUpdate(ApiModel):
    """Only the fields that are sent change; `title` cannot be cleared."""

    title: str | None = Field(default=None, min_length=1)
    folder: str | None = None


class DocumentVersionUpdate(ApiModel):
    """Only the fields that are sent change; null clears a date or the note."""

    valid_from: date | None = None
    valid_to: date | None = None
    note: str | None = None


class TranslationRequestOut(ApiModel):
    clause_id: UUID
    job_id: UUID


class ClauseDiffItem(ApiModel):
    clause_no: str
    heading: str | None = None
    excerpt: str
    # Changed clauses only: the opening of the text in the `from` version.
    from_excerpt: str | None = None


class ClauseDiffCounts(ApiModel):
    added: int
    removed: int
    changed: int
    same: int


class VersionCompareResponse(ApiModel):
    document_id: UUID
    from_version_id: UUID
    to_version_id: UUID
    counts: ClauseDiffCounts
    added: list[ClauseDiffItem]
    removed: list[ClauseDiffItem]
    changed: list[ClauseDiffItem]
    same: list[ClauseDiffItem]
