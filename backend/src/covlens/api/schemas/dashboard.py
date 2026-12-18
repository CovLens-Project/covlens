from datetime import date, datetime

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Period, ProjectRef
from covlens.api.schemas.findings import FindingRow
from covlens.api.schemas.projects import ProjectSummary
from covlens.api.schemas.runs import RunSummary
from covlens.domain.types import CheckReason, RunStatus, TodoKind, TodoTask


class PeriodOption(ApiModel):
    key: str
    label: str


class DashboardKpis(ApiModel):
    assets: int
    checks_done: int
    checks_total: int
    suspected_breach: int
    caution: int
    undeterminable: int
    review_pending: int


class TodoItem(ApiModel):
    kind: TodoKind
    task: TodoTask
    project: ProjectRef
    count: int = Field(ge=0)
    # Follow-up actions carry their own text and the report they came from.
    title: str | None = None
    report: str | None = None
    owner: str | None = None
    due: date | None = None
    overdue: bool = False


class AttentionFinding(ApiModel):
    """A stored finding that is not normal, for the "먼저 처리할 일 / 점검 결과" list.

    Ordered by verdict only (suspected breach, caution, undeterminable); there is no
    separate priority score, so the screen shows the verdict as it is (D-59).
    """

    finding: FindingRow
    project: ProjectRef
    run_no: str
    period_label: str


class RecentRun(ApiModel):
    run: RunSummary
    period_label: str
    # The reason is optional when a check is started, and such a run is still a recent run.
    reason: CheckReason | None = None
    report_version: int | None = None


class DashboardResponse(ApiModel):
    periods: list[PeriodOption]
    period: str | None = None
    kpis: DashboardKpis
    status_counts: dict[RunStatus, int]
    todos: list[TodoItem]
    attention_findings: list[AttentionFinding] = Field(default_factory=list)
    risky_assets: list[ProjectSummary]
    recent_runs: list[RecentRun]
    refreshed_at: datetime


class DueCheck(ApiModel):
    """A contract test period of an asset that has no run yet ("접수할 점검")."""

    project: ProjectRef
    period_label: str
    period: Period
    test_date: date | None = None
