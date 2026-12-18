from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Evidence
from covlens.api.schemas.findings import Consistency
from covlens.domain.types import MappingStatus, RuleStatus


class ApprovalRecord(ApiModel):
    approved_by: UUID
    approved_by_name: str | None = None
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
    # The mapped cell as the model snapshot stores it (screen "재무모델 확인", 엑셀 값).
    value: Decimal | str | None = None
    unit: str | None = None
    # Consistency result a finding on this metric stored in the newest run; None when no run
    # has compared the metric yet. Never compared here (rule 1).
    consistency: Consistency | None = None
    consistency_run_id: UUID | None = None


class FormulaRef(ApiModel):
    """A cell the mapped cell's formula reads. Unresolved when the model snapshot lacks it."""

    sheet: str
    cell: str
    row_label: str | None = None
    value: Decimal | str | None = None
    unit: str | None = None
    resolved: bool


class RuleBasisLabel(ApiModel):
    """Clause a rule rests on, shown as `document_title clause_no`."""

    evidence_id: str
    document_title: str
    clause_no: str


class MappingRuleUse(ApiModel):
    """Newest version of a rule slot that reads the mapping's metric (screen 19)."""

    rule_version_id: UUID
    slot_key: str
    status: RuleStatus
    metric: str
    comparator: str
    threshold: object
    formula_id: str | None = None
    run_id: UUID
    basis: list[RuleBasisLabel] = Field(default_factory=list)
    approvals: list[ApprovalRecord] = Field(default_factory=list)


class MappingDetail(MappingOut):
    document_version_id: UUID
    row_label: str | None = None
    # The cell's own formula, when the model stores one (screen 19).
    formula: str | None = None
    formula_refs: list[FormulaRef] = Field(default_factory=list)
    approvals: list[ApprovalRecord] = Field(default_factory=list)
    # Rules compared against this metric: `metric` equal or listed in `input_refs`.
    used_by: list[MappingRuleUse] = Field(default_factory=list)
