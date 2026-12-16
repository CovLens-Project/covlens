from datetime import datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Evidence
from covlens.domain.types import RunStatus


class ReportSentence(ApiModel):
    text: str
    evidence: list[Evidence] = Field(default_factory=list)


class ReportSection(ApiModel):
    key: str
    title: str
    sentences: list[ReportSentence]


class ValidationIssue(ApiModel):
    section_key: str
    sentence_index: int | None = None
    code: str
    message: str


class ReportValidation(ApiModel):
    passed: bool
    issues: list[ValidationIssue] = Field(default_factory=list)


class ReportDraft(ApiModel):
    run_id: UUID
    input_set_id: UUID
    version: int
    is_mock: bool
    sections: list[ReportSection]
    validation: ReportValidation
    edited_by: UUID | None = None


class ReportDraftPutRequest(ApiModel):
    sections: list[ReportSection]


class PublishResponse(ApiModel):
    status: RunStatus


class ReportListItem(ApiModel):
    run_id: UUID
    run_no: str
    project_id: UUID
    is_mock: bool
    version: int | None = None
    published: bool
    publication_id: UUID | None = None
    published_at: datetime | None = None
    updated_at: datetime


class WatchlistProposal(ApiModel):
    finding_id: UUID
    reason: str
    recheck_date: str | None = None


class Publication(ApiModel):
    id: UUID
    run_id: UUID
    version: int
    is_mock: bool
    published_by: str  # user id or "auto" (05 §2.6)
    published_at: datetime
    verdict_table: list[dict[str, object]]
    cause_report: list[ReportSection]
    watchlist: list[WatchlistProposal]
    questionnaire: list[str]
