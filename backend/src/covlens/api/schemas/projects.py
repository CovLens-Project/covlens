from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Quantity
from covlens.api.schemas.runs import RunCounts
from covlens.domain.types import (
    ActualNature,
    AssetType,
    Country,
    Readiness,
    RunMode,
    RunStatus,
    Strategy,
)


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


class RulesSummary(ApiModel):
    """Tail of the asset "규칙·매핑" tab: extraction state and approval progress."""

    extracted: bool
    rules_approved: int = Field(ge=0)
    rules_total: int = Field(ge=0)
    mappings_approved: int = Field(ge=0)
    mappings_total: int = Field(ge=0)


class ProjectDetail(ProjectSummary):
    auto_publish: bool
    document_count: int
    # Asset tab tails of wireframe v3; None until the server can fill them.
    documents_ready: int | None = None
    rules_summary: RulesSummary | None = None
    actuals_count: int | None = None
    run_count: int | None = None


class ActualSnapshot(ApiModel):
    """One operating-actuals or public-data snapshot registered for an asset."""

    id: UUID
    title: str
    period_label: str
    nature: ActualNature
    version: str
    unit: str
    validation: str
    document_id: UUID | None = None
