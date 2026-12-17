from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Evidence, ProjectRef
from covlens.domain.types import CheckReason, RunStatus, Verdict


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
    detail: str = ""  # the offending id, number, date or phrase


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
    # Proposals the draft step stored for the reviewer to see before publishing (D-42).
    watchlist: list["WatchlistProposal"] = Field(default_factory=list)


class ReportSentenceIn(ApiModel):
    text: str
    # Ids only: the screen need not send evidence objects back (D-42).
    evidence_ids: list[str] = Field(default_factory=list)


class ReportSectionIn(ApiModel):
    # An existing item key edits that finding's paragraph; anything else is a paragraph a person
    # added.
    key: str
    sentences: list[ReportSentenceIn]


class ReportDraftPutRequest(ApiModel):
    sections: list[ReportSectionIn]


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


class RejectRunRequest(ApiModel):
    # Blank is checked in the route so that empty and whitespace-only share one code (D-57).
    reason: str


class RejectRunResponse(ApiModel):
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
    period_start: date | None = None
    period_end: date | None = None
    reason: CheckReason | None = None
    published_by_name: str | None = None
    superseded: bool = False


class WatchlistProposal(ApiModel):
    finding_id: UUID
    reason: str
    recheck_date: str | None = None
    # Display title and verdict of the finding it watches, read from the finding row.
    title: str | None = None
    verdict: Verdict | None = None
    # The finding's row key: the screen names xref and sub-rows as the verdict table does (D-56).
    item_key: str | None = None


class PublicationMarket(ApiModel):
    """A market summary kept in the bundle: reference context, not a verdict input (SR-16)."""

    provider: str
    indicator: str
    period_start: datetime
    period_end: datetime
    summary: dict[str, object]
    attribution: str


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
    period_start: date | None = None
    period_end: date | None = None
    reference_date: date | None = None
    published_by_name: str | None = None
    previous_publication_id: UUID | None = None
    previous_version: int | None = None
    # The publisher's note, read from the stored bundle (D-42); None for an auto publish.
    review_comment: str | None = None
    # Read from the stored bundle (D-08); None for a bundle written before the field existed.
    market: list[PublicationMarket] | None = None
