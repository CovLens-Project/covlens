from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Quantity
from covlens.api.schemas.runs import RunCounts
from covlens.domain.types import (
    ActualNature,
    AssetType,
    CheckCycle,
    Country,
    Readiness,
    RunStatus,
    Strategy,
)


class LatestRunBrief(ApiModel):
    id: UUID
    run_no: str
    status: RunStatus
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
    # Asset settings of wireframe v3 ("자산 설정"); None until stored.
    timezone: str | None = None
    description: str | None = None
    owner: str | None = None
    reviewer: str | None = None
    check_cycle: CheckCycle | None = None


class ProjectCreate(ApiModel):
    """New asset from the "신규 투자 자산 등록" form."""

    name: str = Field(min_length=1)
    code: str = Field(min_length=1)
    language: str = Field(min_length=2)
    profile: AssetProfile
    timezone: str = Field(min_length=1)
    description: str | None = None
    owner: str = Field(min_length=1)
    reviewer: str | None = None
    check_cycle: CheckCycle = CheckCycle.QUARTERLY
    auto_publish: bool = False


class ProjectUpdate(ApiModel):
    """Partial change from "자산 설정"; approved rules and run history stay as they are."""

    name: str | None = Field(default=None, min_length=1)
    language: str | None = Field(default=None, min_length=2)
    profile: AssetProfile | None = None
    timezone: str | None = None
    description: str | None = None
    owner: str | None = None
    reviewer: str | None = None
    check_cycle: CheckCycle | None = None
    auto_publish: bool | None = None
    archived: bool | None = None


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
