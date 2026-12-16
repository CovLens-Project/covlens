from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Evidence, ProjectRef
from covlens.domain.types import CheckReason, RunStatus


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
    sections: list[ReportSection]
    validation: ReportValidation
    edited_by: UUID | None = None


class ReportDraftPutRequest(ApiModel):
    sections: list[ReportSection]


class FollowUp(ApiModel):
    """A to-do recorded with the published report; owner and due date may be filled in later."""

    item: str = Field(min_length=1)
    owner: str | None = None
    due: date | None = None


class PublishRequest(ApiModel):
    # Stored with the publication (wireframe v3 검토 · 발행).
    comment: str | None = None
    follow_ups: list[FollowUp] = Field(default_factory=list)


class PublishResponse(ApiModel):
    status: RunStatus


class ReportListItem(ApiModel):
    run_id: UUID
    run_no: str
    project_id: UUID
    version: int | None = None
    published: bool
    publication_id: UUID | None = None
    published_at: datetime | None = None
    updated_at: datetime
    # Wireframe v3 report table: asset, period, kind, publisher, replaced by a later version.
    project: ProjectRef | None = None
    period_label: str | None = None
    reason: CheckReason | None = None
    published_by_name: str | None = None
    superseded: bool = False


class WatchlistProposal(ApiModel):
    finding_id: UUID
    reason: str
    recheck_date: str | None = None


class Publication(ApiModel):
    id: UUID
    run_id: UUID
    version: int
    published_by: str  # user id or "auto" (05 §2.6)
    published_at: datetime
    verdict_table: list[dict[str, object]]
    cause_report: list[ReportSection]
    watchlist: list[WatchlistProposal]
    questionnaire: list[str]
    # Header of the issued document and the link to the version it replaced (SR-26).
    project: ProjectRef | None = None
    run_no: str | None = None
    period_label: str | None = None
    reference_date: date | None = None
    published_by_name: str | None = None
    previous_publication_id: UUID | None = None
    previous_version: int | None = None
