from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Period, ProjectRef
from covlens.domain.types import (
    DocumentRole,
    ExclusionReason,
    RunMode,
    RunStatus,
    StepStatus,
)


class RunRequest(ApiModel):
    """Body of both `POST /runs:preview` and `POST /runs` (05 §2.4)."""

    project_id: UUID
    period: Period
    reference_date: date
    mode: RunMode
    apply_mock_defaults: bool = False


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
    mode: RunMode
    is_mock: bool
    period: Period
    reference_date: date
    status: RunStatus
    current_node: str | None = None
    counts: RunCounts
    created_at: datetime
    updated_at: datetime
    # Display name of the checked period in the asset's calendar ("2030/31 2분기").
    period_label: str | None = None


class RunDetail(RunSummary):
    apply_mock_defaults: bool
    input_set_id: UUID | None = None
    steps: list[RunStep]
    inputs: list[RunInput]
    exclusions: list[RunExclusion]
    missing: list[str]
    warnings: list[RunWarning]
    parent_run_id: UUID | None = None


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
