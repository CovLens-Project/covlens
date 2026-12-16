from datetime import datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel
from covlens.domain.types import HistoryKind, RunStatus


class HistoryItem(ApiModel):
    at: datetime
    kind: HistoryKind
    run_id: UUID | None = None
    run_no: str | None = None
    project_id: UUID | None = None
    actor: str  # user id or "agent"
    summary: str
    actor_name: str | None = None
    rule_version_label: str | None = None


class AuditEvent(ApiModel):
    at: datetime
    actor: str  # user id or "agent"
    event: str
    target: str | None = None
    data: dict[str, object] = Field(default_factory=dict)


class InputSetAudit(ApiModel):
    input_set_id: UUID
    previous_input_set_id: UUID | None = None
    inputs: list[dict[str, object]]


class LlmCallSummary(ApiModel):
    task: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class RunLink(ApiModel):
    id: UUID
    run_no: str
    status: RunStatus


class AuditResponse(ApiModel):
    run_id: UUID
    events: list[AuditEvent]
    input_sets: list[InputSetAudit]
    rule_version_ids: list[UUID]
    llm_calls: list[LlmCallSummary]
    previous_run: RunLink | None = None
    next_run: RunLink | None = None
