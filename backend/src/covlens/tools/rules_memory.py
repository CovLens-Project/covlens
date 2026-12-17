"""Long-term memory of approved rules: `count`, `get`, `approve_rule`, prior feedback (03 §5, §4.5).

Approved rules live in `approvals` (scope `long_term`) and the `rule_versions` they point at
(03 §5.1, D-32). Reuse is decided by the body hash of the basis clauses, not by the document
version: a new version whose clause text is unchanged still reuses the rule (CASE-1 SC4); a
changed text revokes the approval with `revoked_reason="basis_changed"`. There is no automatic
approval: `approve_rule` needs a reviewer id (D-32). The caller commits.
"""

import datetime as dt
import uuid
from collections.abc import Collection

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select, String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Approval, AuditEvent, ReviewDecision, ReviewRequest, RuleVersion
from covlens.domain.types import ApprovalScope, DecisionAction, RuleStatus

BASIS_CHANGED = "basis_changed"
EXTRACTED_EVENT = "rule_extracted"
EXTRACTION_REUSED_EVENT = "rule_extraction_reused"
# Only a rule still waiting for a person is copied: approved rules take the approval path in
# `get`, and a rejected, revised or superseded one says the extraction was not accepted as is.
_COPYABLE = (RuleStatus.PENDING_APPROVAL.value, RuleStatus.NEEDS_HUMAN.value)
_LOOKBACK = 20
_RULE = "rule"
_FEEDBACK_ACTIONS = (DecisionAction.REJECT.value, DecisionAction.REVISE.value)


class PriorFeedback(BaseModel):
    """A reviewer's earlier reject or revise on the same slot, for the re-extraction prompt."""

    model_config = ConfigDict(frozen=True)

    action: str
    reason: str
    rule_version_id: uuid.UUID
    decided_at: dt.datetime


def _active_approvals(
    project_id: uuid.UUID, slot_key: str | None = None
) -> Select[Approval, RuleVersion]:
    query = (
        select(Approval, RuleVersion)
        .join(RuleVersion, RuleVersion.id == Approval.target_id)
        .where(
            Approval.target_kind == _RULE,
            Approval.scope == ApprovalScope.LONG_TERM.value,
            Approval.revoked_reason.is_(None),
            RuleVersion.project_id == project_id,
            # A rejected rule is never offered again, whatever approval row it may carry.
            RuleVersion.status != RuleStatus.REJECTED.value,
        )
    )
    if slot_key is not None:
        query = query.where(RuleVersion.slot_key == slot_key)
    return query


async def count(session: AsyncSession, project_id: uuid.UUID) -> int:
    """Approved, not revoked rules of the project (intake summary, 03 §4.1)."""
    query = _active_approvals(project_id).with_only_columns(func.count(Approval.id))
    return (await session.execute(query)).scalar_one()


async def get(
    session: AsyncSession,
    project_id: uuid.UUID,
    slot_key: str,
    current_clause_hashes: Collection[str],
) -> RuleVersion | None:
    """The newest approved rule of the slot when every basis clause text is unchanged.

    If any basis hash is missing from `current_clause_hashes` the approval is revoked
    (`basis_changed`) and None is returned so the caller extracts again. An approval that
    recorded no basis hashes cannot be checked, so it is treated as changed.
    """
    query = _active_approvals(project_id, slot_key).order_by(
        Approval.approved_at.desc(), Approval.created_at.desc()
    )
    row = (await session.execute(query.limit(1))).first()
    if row is None:
        return None
    approval: Approval = row[0]
    rule: RuleVersion = row[1]
    basis = set(approval.basis_clause_hashes)
    if basis and basis <= set(current_clause_hashes):
        return rule
    approval.revoked_reason = BASIS_CHANGED
    await session.flush()
    return None


async def approve_rule(
    session: AsyncSession,
    rule_version_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    *,
    run_id: uuid.UUID | None,
    approved_at: dt.datetime,
) -> Approval:
    """Record a human approval into long-term memory. The basis hashes are the rule's own."""
    rule = await session.get(RuleVersion, rule_version_id)
    if rule is None:
        raise LookupError(f"rule version {rule_version_id} not found")
    approval = Approval(
        target_kind=_RULE,
        target_id=rule.id,
        approved_by=reviewer_id,
        scope=ApprovalScope.LONG_TERM.value,
        run_id=run_id,
        basis_clause_hashes=list(rule.basis_clause_hashes),
        approved_at=approved_at,
    )
    session.add(approval)
    await session.flush()
    return approval


async def prior_feedback(
    session: AsyncSession, project_id: uuid.UUID, slot_key: str, *, limit: int = 3
) -> list[PriorFeedback]:
    """Newest reject or revise reasons on earlier rules of this slot (03 §5.1)."""
    query = (
        select(ReviewDecision, RuleVersion.id)
        .join(ReviewRequest, ReviewRequest.id == ReviewDecision.request_id)
        .join(RuleVersion, RuleVersion.id == ReviewRequest.target_id)
        .where(
            ReviewRequest.kind.in_(("rule", "interpretation")),
            RuleVersion.project_id == project_id,
            RuleVersion.slot_key == slot_key,
            ReviewDecision.action.in_(_FEEDBACK_ACTIONS),
        )
        .order_by(ReviewDecision.created_at.desc())
        .limit(limit)
    )
    return [
        PriorFeedback(
            action=decision.action,
            reason=decision.reason,
            rule_version_id=rule_id,
            decided_at=decision.created_at,
        )
        for decision, rule_id in (await session.execute(query)).all()
    ]


def record_extraction(
    session: AsyncSession,
    rule: RuleVersion,
    *,
    bundle_hashes: Collection[str],
    prompt_key: str,
    copied_from: uuid.UUID | None = None,
) -> None:
    """What one extraction read: the body hashes of its whole evidence bundle and the prompt
    versions. `rule_versions` keeps only the cited clauses, so this is the audit record that
    lets a later run see that nothing it would read has changed (no schema change)."""
    session.add(
        AuditEvent(
            run_id=rule.run_id,
            actor="system:resolve_rules",
            event=EXTRACTED_EVENT if copied_from is None else EXTRACTION_REUSED_EVENT,
            target=str(rule.id),
            data={
                "slot_key": rule.slot_key,
                "bundle_hashes": sorted(set(bundle_hashes)),
                "prompt_key": prompt_key,
                **({"copied_from": str(copied_from)} if copied_from else {}),
            },
        )
    )


async def find_unchanged_extraction(
    session: AsyncSession,
    project_id: uuid.UUID,
    slot_key: str,
    *,
    bundle_hashes: Collection[str],
    prompt_key: str,
) -> RuleVersion | None:
    """The newest earlier extraction of the slot that still waits for a person and read exactly
    these clause bodies with these prompts. A rejected one is never offered."""
    rows = await session.execute(
        select(RuleVersion, AuditEvent)
        .join(AuditEvent, AuditEvent.target == cast(RuleVersion.id, String))
        .where(
            AuditEvent.event.in_((EXTRACTED_EVENT, EXTRACTION_REUSED_EVENT)),
            RuleVersion.project_id == project_id,
            RuleVersion.slot_key == slot_key,
            RuleVersion.status.in_(_COPYABLE),
        )
        .order_by(AuditEvent.at.desc(), RuleVersion.created_at.desc())
        .limit(_LOOKBACK)
    )
    wanted = sorted(set(bundle_hashes))
    for rule, event in rows.all():
        data = event.data or {}
        if data.get("bundle_hashes") == wanted and data.get("prompt_key") == prompt_key:
            return rule
    return None
