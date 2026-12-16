from datetime import datetime
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Evidence
from covlens.domain.types import MappingStatus, RuleStatus


class ApprovalRecord(ApiModel):
    approved_by: UUID
    run_id: UUID | None = None
    approved_at: datetime
    revoked_reason: str | None = None


class RuleInterpretation(ApiModel):
    label: str
    description: str


class RuleVersionOut(ApiModel):
    id: UUID
    project_id: UUID
    slot_key: str
    metric: str
    comparator: str
    threshold: dict[str, object]
    period: str | None = None
    deductions: list[dict[str, object]] = Field(default_factory=list)
    consequence: str | None = None
    formula_id: str | None = None
    status: RuleStatus
    author: str
    quote: str | None = None
    approvals: list[ApprovalRecord] = Field(default_factory=list)
    is_mock: bool


class RuleVersionDetail(RuleVersionOut):
    # Metric keys the rule reads, as `RuleDraft.input_refs` writes them (D-04).
    input_refs: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    interpretations: list[RuleInterpretation] | None = None
    supersedes_id: UUID | None = None


class MappingOut(ApiModel):
    id: UUID
    project_id: UUID
    metric: str
    sheet: str
    cell: str
    status: MappingStatus
    definition_note: str | None = None
    is_mock: bool
