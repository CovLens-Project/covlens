"""04 §2.4 rules and approvals."""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy.orm import Mapped

from covlens.db.base import Base, IdMixin, fk, in_check, jsonb, text_array, values_of
from covlens.domain.types import ApprovalScope, RuleStatus

APPROVAL_TARGET_KINDS = ("rule", "mapping")


class RuleVersion(IdMixin, Base):
    __tablename__ = "rule_versions"
    __table_args__ = (in_check("status", values_of(RuleStatus)),)

    project_id: Mapped[uuid.UUID] = fk("projects", index=True)
    slot_key: Mapped[str]
    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    metric: Mapped[str]
    comparator: Mapped[str]
    threshold: Mapped[Any] = jsonb()
    period: Mapped[str | None]
    deductions: Mapped[Any | None] = jsonb(nullable=True)
    consequence: Mapped[str | None]
    formula_id: Mapped[str]
    input_refs: Mapped[Any] = jsonb()
    evidence_ids: Mapped[list[str]] = text_array()
    basis_clause_hashes: Mapped[list[str]] = text_array()
    quote: Mapped[str | None]
    status: Mapped[str]
    interpretations: Mapped[Any | None] = jsonb(nullable=True)
    author: Mapped[str]
    supersedes_id: Mapped[uuid.UUID | None] = fk("rule_versions", nullable=True)


class Approval(IdMixin, Base):
    __tablename__ = "approvals"
    __table_args__ = (
        in_check("target_kind", APPROVAL_TARGET_KINDS),
        in_check("scope", values_of(ApprovalScope)),
    )

    target_kind: Mapped[str]
    target_id: Mapped[uuid.UUID]
    approved_by: Mapped[uuid.UUID] = fk("users")
    scope: Mapped[str]
    run_id: Mapped[uuid.UUID | None] = fk("runs", nullable=True, index=True)
    basis_clause_hashes: Mapped[list[str]] = text_array()
    approved_at: Mapped[dt.datetime]
    revoked_reason: Mapped[str | None]


class MissingTypeApproval(IdMixin, Base):
    """A reviewer confirmed that these contract and licence versions have no clause of the type.

    Long-term memory like an approved rule (D-32, D-43 (4)): the same document versions are not
    asked again; a different set is.
    """

    __tablename__ = "missing_type_approvals"

    project_id: Mapped[uuid.UUID] = fk("projects", index=True)
    clause_type: Mapped[str]
    document_set_hash: Mapped[str]
    approved_by: Mapped[uuid.UUID] = fk("users")
    run_id: Mapped[uuid.UUID | None] = fk("runs", nullable=True)
    approved_at: Mapped[dt.datetime]
    revoked_reason: Mapped[str | None]


class CoverageReport(IdMixin, Base):
    __tablename__ = "coverage_reports"

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    slot_template_version: Mapped[str]
    by_type: Mapped[Any] = jsonb()
