from datetime import datetime
from decimal import Decimal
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


class FormulaRef(ApiModel):
    """A cell the mapped cell's formula reads. Unresolved when the model snapshot lacks it."""

    sheet: str
    cell: str
    row_label: str | None = None
    value: Decimal | str | None = None
    unit: str | None = None
    resolved: bool


class MappingDetail(MappingOut):
    document_version_id: UUID
    row_label: str | None = None
    value: Decimal | str | None = None
    unit: str | None = None
    # The cell's own formula, when the model stores one (screen 19).
    formula: str | None = None
    formula_refs: list[FormulaRef] = Field(default_factory=list)
    approvals: list[ApprovalRecord] = Field(default_factory=list)
