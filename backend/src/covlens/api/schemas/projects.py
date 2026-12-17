from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, ListResponse, Quantity
from covlens.api.schemas.runs import ReviewTally, RunCounts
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
    # Display name of the checked period ("2026 Q3"), the same key the dashboard shows.
    period_label: str | None = None
    counts: RunCounts | None = None
    created_at: datetime | None = None
    review_tally: ReviewTally | None = None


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


class FactorTreeOut(ApiModel):
    metric: str
    decompose_by: str
    # Share of the gap that may stay unexplained before the cause is sent to review.
    residual_threshold_ratio: Decimal


class CauseOut(ApiModel):
    key: str
    name_ko: str


class AlertPolicyOut(ApiModel):
    """Read-only alert policy of an asset, from its repository config (05 §2.3, screen 20).

    Only the fields below are exposed, never the config file itself. A null ratio means the
    asset's check has no such threshold (a date comparison, or a generic asset).
    """

    project_id: UUID
    config_key: str
    # D-23: the policy values are mock until the owner supplies real ones.
    is_mock: bool
    margin_caution_ratio: Decimal | None = None
    material_deviation_ratio: Decimal | None = None
    factor_tree: list[FactorTreeOut] = Field(default_factory=list)
    cause_dictionary: list[CauseOut] = Field(default_factory=list)
    market_indicators: list[str] = Field(default_factory=list)


class ActualPoint(ApiModel):
    document_version_id: UUID
    metric: str
    ts: datetime
    value: Decimal | None = None
    unit: str | None = None
    flags: dict[str, object] | None = None


class OutageOut(ApiModel):
    id: UUID
    document_version_id: UUID
    outage_id: str
    start_ts: datetime
    end_ts: datetime
    energy_mwh: Decimal | None = None
    approval_doc_version_id: UUID | None = None
    notice_doc_version_id: UUID | None = None


class ActualBucket(ApiModel):
    """Monthly aggregate of one metric and unit; the month is a UTC `YYYY-MM` string (D-58)."""

    metric: str
    month: str
    unit: str | None = None
    count: int
    sum: Decimal | None = None
    mean: Decimal | None = None
    min: Decimal | None = None
    max: Decimal | None = None


class ActualsResponse(ListResponse[ActualSnapshot]):
    """Snapshots plus the time series and outage events inside the asked window."""

    series: list[ActualPoint] = Field(default_factory=list)
    outages: list[OutageOut] = Field(default_factory=list)
    # Filled only when `bucket=month` is asked; then `series` is empty (D-58).
    buckets: list[ActualBucket] = Field(default_factory=list)
