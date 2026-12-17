from datetime import date, datetime
from uuid import UUID

from pydantic import ConfigDict, Field

from covlens.api.schemas.common import ApiModel, Period, ProjectRef
from covlens.domain.types import (
    CheckReason,
    DocumentRole,
    ExclusionReason,
    ItemExclusionReason,
    RunStatus,
    StepStatus,
)


class RunRequest(ApiModel):
    """Body of both `POST /runs:preview` and `POST /runs` (05 §2.4).

    Unknown fields are ignored, not rejected: clients written before D-32 still send the
    removed `mode` and `apply_mock_defaults`.
    """

    model_config = ConfigDict(extra="ignore")

    project_id: UUID
    period: Period
    reference_date: date
    # Why the check was started (05 §2.4); stored as given, never inferred.
    reason: CheckReason | None = None


class RunStep(ApiModel):
    node: str
    label: str
    stage: int = Field(ge=1, le=3)
    status: StepStatus
    started_at: datetime | None = None
    ended_at: datetime | None = None
    summary: dict[str, int] = Field(default_factory=dict)


class RunCounts(ApiModel):
    normal: int = 0
    caution: int = 0
    suspected_breach: int = 0
    undeterminable: int = 0
    human_check: int = 0
    pending_approval: int = 0
    # Approved rules left out of this run (not yet due or outside the period)
    # and approved rules that produced no finding.
    excluded: int = 0
    unevaluated: int = 0


class ReviewTally(ApiModel):
    """Items of the run's current round that wait for a person (banner "결정할 항목 N건").

    `decisions` are review requests still open (a person must decide); `checklist` are the
    verdict rows to read and sign off. Both are counted from stored rows.
    """

    decisions: int = 0
    checklist: int = 0
    checklist_unchecked: int = 0


class RunInput(ApiModel):
    role: DocumentRole
    title: str
    version_label: str
    is_mock: bool
    sha256: str


class RunExclusion(ApiModel):
    title: str
    version_label: str | None = None
    reason: ExclusionReason


class RunWarning(ApiModel):
    code: str
    message: str


class RunSummary(ApiModel):
    id: UUID
    run_no: str
    project: ProjectRef
    period: Period
    reference_date: date
    status: RunStatus
    current_node: str | None = None
    counts: RunCounts
    created_at: datetime
    updated_at: datetime
    # Display name of the checked period ("2026 Q3"), the same key the dashboard shows.
    period_label: str | None = None
    reason: CheckReason | None = None
    # 1 for the first run of a period; each re-run of the same period adds one.
    revision: int | None = None
    next_test_date: date | None = None
    # 분석 이력 table: the rule set the run pinned ("규칙 v2 (승인 6개)") and the run it re-ran.
    rules_label: str | None = None
    previous_run_no: str | None = None
    review_tally: ReviewTally | None = None


class ExcludedItem(ApiModel):
    title: str
    rule_titles: list[str] = Field(default_factory=list)
    reason: ItemExclusionReason
    # The test or start date the reason refers to.
    due_date: date | None = None


class RunDetail(RunSummary):
    input_set_id: UUID | None = None
    steps: list[RunStep]
    inputs: list[RunInput]
    exclusions: list[RunExclusion]
    missing: list[str]
    warnings: list[RunWarning]
    parent_run_id: UUID | None = None
    excluded_items: list[ExcludedItem] = Field(default_factory=list)


class VersionConflict(ApiModel):
    role: DocumentRole
    candidate_version_ids: list[UUID]


class RunPreviewResponse(ApiModel):
    inputs: list[RunInput]
    exclusions: list[RunExclusion]
    missing: list[str]
    version_conflicts: list[VersionConflict]
    warnings: list[RunWarning]


class RunCreateResponse(ApiModel):
    run: RunDetail
    existing: bool


class RetryResponse(ApiModel):
    status: RunStatus


class CoverageSlot(ApiModel):
    slot_key: str
    status: str
    rule_version_id: UUID | None = None
    reason: str | None = None


class CoverageType(ApiModel):
    clause_type: str
    always_extract: bool
    labelled_clauses: int
    has_rule: bool
    # No rule was made for this type; `confirmed_absent` says a reviewer confirmed that the
    # documents hold no such clause (D-43 (4)).
    missing: bool
    confirmed_absent: bool
    slots: list[CoverageSlot] = Field(default_factory=list)


class CoverageResponse(ApiModel):
    run_id: UUID
    input_set_id: UUID
    slot_template_version: str
    created_at: datetime
    types: list[CoverageType]


class MarketSnapshotOut(ApiModel):
    id: UUID
    provider: str
    indicator: str
    period_start: datetime
    period_end: datetime
    summary: dict[str, object]
    attribution: str
    fetched_at: datetime
