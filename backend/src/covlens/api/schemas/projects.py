from datetime import date, datetime
from uuid import UUID

from covlens.api.schemas.common import ApiModel
from covlens.domain.types import RunStatus


class LatestRunBrief(ApiModel):
    id: UUID
    run_no: str
    status: RunStatus
    period_start: date
    period_end: date
    updated_at: datetime


class ProjectSummary(ApiModel):
    id: UUID
    code: str
    name: str
    language: str
    latest_run: LatestRunBrief | None = None


class ProjectDetail(ProjectSummary):
    auto_publish: bool
    document_count: int
