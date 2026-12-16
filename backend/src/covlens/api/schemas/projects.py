from datetime import date, datetime
from uuid import UUID

from covlens.api.schemas.common import ApiModel, Quantity
from covlens.api.schemas.runs import RunCounts
from covlens.domain.types import AssetType, Country, Readiness, RunMode, RunStatus, Strategy


class LatestRunBrief(ApiModel):
    id: UUID
    run_no: str
    mode: RunMode
    status: RunStatus
    is_mock: bool
    period_start: date
    period_end: date
    updated_at: datetime
    # Display name of the checked period in the asset's own calendar ("2024/25 3분기").
    period_label: str | None = None
    counts: RunCounts | None = None


class AssetProfile(ApiModel):
    asset_type: AssetType
    capacity: Quantity
    strategy: Strategy
    country: Country


class ProjectSummary(ApiModel):
    id: UUID
    code: str
    name: str
    language: str
    latest_run: LatestRunBrief | None = None
    # Asset-list columns of wireframe v3; None until the server can fill them.
    profile: AssetProfile | None = None
    readiness: Readiness | None = None
    review_pending: int | None = None
    next_test_date: date | None = None
    latest_actual_date: date | None = None
    archived: bool | None = None


class ProjectDetail(ProjectSummary):
    auto_publish: bool
    document_count: int
