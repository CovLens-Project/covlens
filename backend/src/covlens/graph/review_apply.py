"""Apply the reviewer's decisions after `human_review` resumes (03 §2.3 table).

Every decision is recorded whatever route the API chose; the route only picks the next node.
Each step checks what is already there, so a node that runs again after a crash between the
write and the checkpoint adds nothing twice. The caller owns the transaction.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import (
    Approval,
    AuditEvent,
    CellMapping,
    Clause,
    CoverageReport,
    Finding,
    ModelCell,
    ReviewDecision,
    ReviewRequest,
    RuleVersion,
    Run,
    RunInput,
)
from covlens.db.models.review import (
    REQUEST_APPROVED,
    REQUEST_REJECTED,
    REQUEST_REVISED,
)
from covlens.domain.reason_codes import ReasonCode
from covlens.domain.types import (
    ApprovalScope,
    DecisionAction,
    Flag,
    MappingStatus,
    ReviewRequestKind,
    RuleStatus,
    Verdict,
)
from covlens.graph.review_core import RuleRevision, interpretation_index, reviewer_actor
from covlens.tools import missing_types, rules_memory
from covlens.tools.search import parse_evidence_id

HUMAN_AUTHOR_PREFIX = "user:"
# D-39 (3): a rejected rule has its own reason code; `overridden_by_review` tells the screen
# it was a person who decided.
REJECTED_RULE_REASON = ReasonCode.RULE_REJECTED


async def sync_outcomes(
    session: AsyncSession, *, run_id: uuid.UUID, input_set_id: uuid.UUID
) -> None:
    """Bring the finding rows in line with what people decided about their rules.

    A rejected rule leaves its items `undeterminable` (03 §2.3); an approved rule or mapping is
    no longer new, so its rows lose the `pending_approval` flag once nothing else they rely on
    is still pending (D-43 (1)). A rejected mapping is not handled here: its route recalculates.
    `compare` rewrites these rows from the rule's stored status whenever a revise sends the run
    back, so the gate runs this again.
    """
    findings = list(
        await session.scalars(
            select(Finding).where(
                Finding.run_id == run_id,
                Finding.input_set_id == input_set_id,
                Finding.rule_version_id.is_not(None),
            )
        )
    )
    rule_ids = {f.rule_version_id for f in findings}
    if not rule_ids:
        return
    rejected = set(
        await session.scalars(
            select(ReviewRequest.target_id).where(
                ReviewRequest.run_id == run_id,
                ReviewRequest.kind.in_(
                    (ReviewRequestKind.RULE.value, ReviewRequestKind.INTERPRETATION.value)
                ),
                ReviewRequest.status == REQUEST_REJECTED,
                ReviewRequest.target_id.in_(rule_ids),
            )
        )
    )
    approved = set(
        await session.scalars(
            select(Approval.target_id).where(
                Approval.target_kind == "rule",
                Approval.scope == ApprovalScope.LONG_TERM.value,
                Approval.revoked_reason.is_(None),
                Approval.target_id.in_(rule_ids),
            )
        )
    )
    statuses = dict(
        (await session.execute(select(RuleVersion.id, RuleVersion.status).where(
            RuleVersion.id.in_(rule_ids)
        ))).all()
    )  # fmt: skip
    pending_cells, approved_cells = await _mapping_cells(session, run_id, input_set_id)
    for finding in findings:
        cells = {
            e.get("evidence_id") for e in finding.evidence or [] if e.get("kind") == "model_cell"
        }
        mapping_pending = bool(cells & pending_cells)
        mapping_settled = bool(cells & approved_cells) and not mapping_pending
        rule_id = finding.rule_version_id
        rule_pending = (
            rule_id is not None
            and statuses.get(rule_id) in _UNSETTLED_RULE_STATUSES
            and rule_id not in approved
        )
        if finding.rule_version_id in rejected:
            finding.verdict = Verdict.UNDETERMINABLE.value
            finding.reason_codes = [REJECTED_RULE_REASON.value]
            finding.flags = [f for f in finding.flags if f != Flag.PENDING_APPROVAL.value]
            finding.overridden_by_review = True
        elif not mapping_pending and (
            finding.rule_version_id in approved or (mapping_settled and not rule_pending)
        ):
            finding.flags = [f for f in finding.flags if f != Flag.PENDING_APPROVAL.value]


_UNSETTLED_RULE_STATUSES = (
    RuleStatus.PENDING_APPROVAL.value,
    RuleStatus.NEEDS_HUMAN.value,
    RuleStatus.HUMAN_REVISED.value,
)


async def _mapping_cells(
    session: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID
) -> tuple[set[str], set[str]]:
    """Evidence ids of the model cells this pass reads, split by mapping state (D-43 (1)).

    A cell with a proposed mapping nobody rejected is pending; a cell with an approved one is
    settled. The ids are the ones compare writes into the finding's model-cell evidence.
    """
    rows = (
        await session.execute(
            select(CellMapping, ModelCell)
            .join(ModelCell, ModelCell.id == CellMapping.model_cell_id)
            .join(RunInput, RunInput.document_version_id == ModelCell.document_version_id)
            .where(RunInput.run_id == run_id, RunInput.input_set_id == input_set_id)
        )
    ).all()
    rejected = set(
        await session.scalars(
            select(ReviewRequest.target_id).where(
                ReviewRequest.kind == ReviewRequestKind.MAPPING.value,
                ReviewRequest.status == REQUEST_REJECTED,
            )
        )
    )
    pending: set[str] = set()
    approved: set[str] = set()
    for mapping, cell in rows:
        evidence_id = f"cell:{cell.document_version_id}:{cell.sheet}!{cell.cell}"
        if mapping.status in (MappingStatus.APPROVED.value, MappingStatus.RUN_APPROVED.value):
            approved.add(evidence_id)
        elif mapping.id not in rejected:
            pending.add(evidence_id)
    return pending, approved


class InvalidDecision(ValueError):
    """A decision the graph cannot apply; the API should have refused it."""


class _Ctx:
    def __init__(
        self, session: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID, now: dt.datetime
    ) -> None:
        self.session = session
        self.run_id = run_id
        self.input_set_id = input_set_id
        self.now = now

    async def audit(
        self, decision: ReviewDecision, event: str, target: str | None, **data: Any
    ) -> None:
        key = str(decision.id)
        known = await self.session.scalars(
            select(AuditEvent).where(
                AuditEvent.run_id == self.run_id,
                AuditEvent.event == event,
                AuditEvent.target == target,
            )
        )
        if any((e.data or {}).get("decision_id") == key for e in known):
            return
        self.session.add(
            AuditEvent(
                run_id=self.run_id,
                actor=reviewer_actor(decision.reviewer_id),
                event=event,
                target=target,
                data={"decision_id": key, **data},
            )
        )


async def apply_decisions(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    decision_ids: list[uuid.UUID],
    now: dt.datetime,
) -> None:
    if not decision_ids:
        return
    decisions = list(
        await session.scalars(
            select(ReviewDecision)
            .where(ReviewDecision.id.in_(decision_ids))
            .order_by(ReviewDecision.created_at, ReviewDecision.id)
        )
    )
    missing = set(decision_ids) - {d.id for d in decisions}
    if missing:
        raise LookupError(f"decisions not found: {sorted(str(m) for m in missing)}")
    if any(d.run_id != run_id for d in decisions):
        raise InvalidDecision("a decision belongs to another run")
    ctx = _Ctx(session, run_id, input_set_id, now)
    for decision in decisions:
        await _apply(ctx, decision)
    await session.flush()
    await sync_outcomes(session, run_id=run_id, input_set_id=input_set_id)


async def _apply(ctx: _Ctx, decision: ReviewDecision) -> None:
    action = DecisionAction(decision.action)
    if action == DecisionAction.REJECT_RUN:
        await ctx.audit(decision, "run_rejected", str(ctx.run_id), reason=decision.reason)
        return
    if action == DecisionAction.SUPPLEMENT:
        await ctx.audit(
            decision,
            "supplement_requested",
            str(decision.request_id) if decision.request_id else str(ctx.run_id),
            reason=decision.reason,
            requested_items=(decision.payload or {}).get("requested_items", []),
        )
        return
    if decision.request_id is None and action == DecisionAction.APPROVE:
        # F-04: the gate stopped without a request (non-normal verdict, human check, auto-publish
        # off); the reviewer confirmed the verdicts, so there is nothing to change.
        await ctx.audit(decision, "run_review_confirmed", str(ctx.run_id), reason=decision.reason)
        return
    if decision.request_id is None:
        raise InvalidDecision(f"{action.value} needs a request")
    request = await ctx.session.get(ReviewRequest, decision.request_id)
    if request is None or request.run_id != ctx.run_id:
        raise InvalidDecision(f"request {decision.request_id} is not part of this run")
    kind = ReviewRequestKind(request.kind)
    handler = _HANDLERS.get((action, kind))
    if handler is None:
        raise InvalidDecision(f"{action.value} does not apply to a {kind.value} request")
    await handler(ctx, decision, request)


async def _rule_of(ctx: _Ctx, request: ReviewRequest) -> RuleVersion:
    rule = await ctx.session.get(RuleVersion, request.target_id) if request.target_id else None
    if rule is None:
        raise InvalidDecision(f"request {request.id} has no rule")
    return rule


def _close(request: ReviewRequest, status: str) -> None:
    request.status = status


async def _has_live_approval(ctx: _Ctx, kind: str, target_id: uuid.UUID) -> bool:
    found = await ctx.session.scalar(
        select(Approval.id)
        .where(
            Approval.target_kind == kind,
            Approval.target_id == target_id,
            Approval.scope == ApprovalScope.LONG_TERM.value,
            Approval.revoked_reason.is_(None),
        )
        .limit(1)
    )
    return found is not None


async def _approve_rule_row(
    ctx: _Ctx, decision: ReviewDecision, rule: RuleVersion, event: str
) -> None:
    approval_id: uuid.UUID | None = None
    if not await _has_live_approval(ctx, "rule", rule.id):
        approval = await rules_memory.approve_rule(
            ctx.session, rule.id, decision.reviewer_id, run_id=ctx.run_id, approved_at=ctx.now
        )
        approval_id = approval.id
    await ctx.audit(
        decision,
        event,
        str(rule.id),
        slot_key=rule.slot_key,
        approval_id=str(approval_id) if approval_id else None,
        basis_clause_hashes=list(rule.basis_clause_hashes),
    )


async def _approve_rule(ctx: _Ctx, decision: ReviewDecision, request: ReviewRequest) -> None:
    await _approve_rule_row(ctx, decision, await _rule_of(ctx, request), "rule_approved")
    _close(request, REQUEST_APPROVED)


async def _approve_mapping(ctx: _Ctx, decision: ReviewDecision, request: ReviewRequest) -> None:
    mapping = await ctx.session.get(CellMapping, request.target_id) if request.target_id else None
    if mapping is None:
        raise InvalidDecision(f"request {request.id} has no mapping")
    approval_id: uuid.UUID | None = None
    if not await _has_live_approval(ctx, "mapping", mapping.id):
        approval = Approval(
            target_kind="mapping",
            target_id=mapping.id,
            approved_by=decision.reviewer_id,
            scope=ApprovalScope.LONG_TERM.value,
            run_id=ctx.run_id,
            basis_clause_hashes=[],
            approved_at=ctx.now,
        )
        ctx.session.add(approval)
        await ctx.session.flush()
        approval_id = approval.id
    mapping.status = MappingStatus.APPROVED.value
    _close(request, REQUEST_APPROVED)
    await ctx.audit(
        decision,
        "mapping_approved",
        str(mapping.id),
        metric=mapping.metric,
        approval_id=str(approval_id) if approval_id else None,
    )


async def _basis_hashes(ctx: _Ctx, evidence_ids: list[str], fallback: list[str]) -> list[str]:
    hashes: list[str] = []
    for evidence_id in evidence_ids:
        version_id, clause_no = parse_evidence_id(evidence_id)
        found = await ctx.session.scalar(
            select(Clause.text_hash).where(
                Clause.document_version_id == version_id, Clause.clause_no == clause_no
            )
        )
        if found is not None:
            hashes.append(found)
    return hashes or list(fallback)


async def _human_successor(
    ctx: _Ctx, decision: ReviewDecision, base: RuleVersion, changes: dict[str, Any]
) -> tuple[RuleVersion, bool]:
    """The reviewer's own version of `base` for this pass; created once."""
    author = f"{HUMAN_AUTHOR_PREFIX}{decision.reviewer_id}"
    existing = await ctx.session.scalar(
        select(RuleVersion).where(
            RuleVersion.supersedes_id == base.id,
            RuleVersion.run_id == ctx.run_id,
            RuleVersion.input_set_id == ctx.input_set_id,
            RuleVersion.author == author,
            RuleVersion.status == RuleStatus.HUMAN_REVISED.value,
        )
    )
    if existing is not None:
        return existing, False
    fields: dict[str, Any] = {
        "metric": base.metric,
        "comparator": base.comparator,
        "threshold": base.threshold,
        "period": base.period,
        "deductions": base.deductions,
        "consequence": base.consequence,
        "formula_id": base.formula_id,
        "input_refs": base.input_refs,
        "evidence_ids": list(base.evidence_ids),
        "basis_clause_hashes": list(base.basis_clause_hashes),
        **changes,
    }
    if "evidence_ids" in changes:
        fields["basis_clause_hashes"] = await _basis_hashes(
            ctx, fields["evidence_ids"], base.basis_clause_hashes
        )
    rule = RuleVersion(
        project_id=base.project_id,
        slot_key=base.slot_key,
        run_id=ctx.run_id,
        input_set_id=ctx.input_set_id,
        quote=base.quote,
        status=RuleStatus.HUMAN_REVISED.value,
        interpretations=None,
        author=author,
        supersedes_id=base.id,
        **fields,
    )
    ctx.session.add(rule)
    await ctx.session.flush()
    return rule, True


async def _revise_rule(ctx: _Ctx, decision: ReviewDecision, request: ReviewRequest) -> None:
    base = await _rule_of(ctx, request)
    try:
        changes = RuleRevision.model_validate(decision.payload or {}).changes()
    except ValueError as exc:
        raise InvalidDecision(f"revise payload is not a rule change: {exc}") from exc
    if not changes:
        raise InvalidDecision("revise needs at least one changed field")
    rule, _ = await _human_successor(ctx, decision, base, changes)
    _close(request, REQUEST_REVISED)
    await ctx.audit(
        decision,
        "rule_revised",
        str(base.id),
        new_rule_version_id=str(rule.id),
        changed=sorted(changes),
    )


async def _choose_interpretation(
    ctx: _Ctx, decision: ReviewDecision, request: ReviewRequest
) -> None:
    base = await _rule_of(ctx, request)
    readings: list[dict[str, Any]] = list(base.interpretations or [])
    choice = (decision.payload or {}).get("interpretation")
    if choice is None:
        raise InvalidDecision("choosing a reading needs payload.interpretation")
    try:
        picked = readings[interpretation_index(str(choice), len(readings))]
    except ValueError as exc:
        raise InvalidDecision(str(exc)) from exc
    changes: dict[str, Any] = {
        "metric": picked["metric"],
        "comparator": picked["comparator"],
        "threshold": picked["threshold"],
        "deductions": picked.get("deductions") or [],
        "evidence_ids": list(picked["evidence_ids"]),
    }
    if picked.get("formula_id"):
        changes["formula_id"] = picked["formula_id"]
    rule, _ = await _human_successor(ctx, decision, base, changes)
    # A chosen reading is a human decision on the rule, so it also goes to long-term memory.
    await _approve_rule_row(ctx, decision, rule, "interpretation_chosen")
    _close(request, REQUEST_APPROVED)


async def _reject(ctx: _Ctx, decision: ReviewDecision, request: ReviewRequest) -> None:
    _close(request, REQUEST_REJECTED)
    if request.kind == ReviewRequestKind.MAPPING.value:
        await ctx.audit(decision, "mapping_rejected", str(request.target_id))
        return
    rule = await _rule_of(ctx, request)
    rule.status = RuleStatus.REJECTED.value  # D-39 (3): the request row stays as the record
    await ctx.audit(decision, "rule_rejected", str(rule.id), slot_key=rule.slot_key)


async def _choose_version(ctx: _Ctx, decision: ReviewDecision, request: ReviewRequest) -> None:
    chosen = (decision.payload or {}).get("document_version_id")
    offered = {str(o["value"]) for o in request.options or []}
    if chosen is None or str(chosen) not in offered:
        raise InvalidDecision("payload.document_version_id is not one of the conflicting versions")
    _close(request, REQUEST_APPROVED)
    await ctx.audit(
        decision,
        "version_chosen",
        str(request.target_id),
        document_version_id=str(chosen),
    )


async def _confirm_missing_type(
    ctx: _Ctx, decision: ReviewDecision, request: ReviewRequest
) -> None:
    """ "No such clause in these documents": kept in long-term memory for this document set."""
    clause_type = (request.impact or {}).get("clause_type")
    if not isinstance(clause_type, str):
        raise InvalidDecision(f"request {request.id} has no clause type")
    project_id = await ctx.session.scalar(select(Run.project_id).where(Run.id == ctx.run_id))
    if project_id is None:
        raise LookupError(f"run {ctx.run_id} not found")
    set_hash = await missing_types.document_set_hash(ctx.session, ctx.run_id, ctx.input_set_id)
    stored = await missing_types.confirm(
        ctx.session,
        project_id=project_id,
        clause_type=clause_type,
        set_hash=set_hash,
        reviewer_id=decision.reviewer_id,
        run_id=ctx.run_id,
        approved_at=ctx.now,
    )
    report = await ctx.session.scalar(
        select(CoverageReport)
        .where(CoverageReport.run_id == ctx.run_id, CoverageReport.input_set_id == ctx.input_set_id)
        .order_by(CoverageReport.created_at.desc())
    )
    if report is not None and clause_type in report.by_type:
        # The report is the screen's view of coverage; reassign so the JSON change is saved.
        report.by_type = {
            **report.by_type,
            clause_type: {**report.by_type[clause_type], "confirmed_absent": True},
        }
    _close(request, REQUEST_APPROVED)
    await ctx.audit(
        decision,
        "missing_type_confirmed",
        clause_type,
        document_set_hash=set_hash,
        stored=stored,
    )


_HANDLERS = {
    (DecisionAction.APPROVE, ReviewRequestKind.RULE): _approve_rule,
    (DecisionAction.APPROVE, ReviewRequestKind.MAPPING): _approve_mapping,
    (DecisionAction.APPROVE, ReviewRequestKind.INTERPRETATION): _choose_interpretation,
    (DecisionAction.APPROVE, ReviewRequestKind.VERSION_CONFLICT): _choose_version,
    (DecisionAction.APPROVE, ReviewRequestKind.MISSING_TYPE): _confirm_missing_type,
    (DecisionAction.REVISE, ReviewRequestKind.RULE): _revise_rule,
    (DecisionAction.REVISE, ReviewRequestKind.INTERPRETATION): _revise_rule,
    (DecisionAction.REJECT, ReviewRequestKind.RULE): _reject,
    (DecisionAction.REJECT, ReviewRequestKind.INTERPRETATION): _reject,
    (DecisionAction.REJECT, ReviewRequestKind.MAPPING): _reject,
}

# The API (F-04) refuses anything outside this table at submit time, so the graph never meets
# a combination it cannot apply (D-39 (6)).
ALLOWED_DECISIONS: frozenset[tuple[DecisionAction, ReviewRequestKind]] = frozenset(_HANDLERS)
