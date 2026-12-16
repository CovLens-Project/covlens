"""Review reads and writes the gate and `human_review` share (03 §2.2, §2.3).

Everything is keyed by `(run_id, input_set_id)`, so a node that runs again in the same pass
adds nothing twice (03 §1). The caller owns the transaction.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import (
    Approval,
    CellMapping,
    ChecklistItem,
    DocumentVersion,
    Finding,
    ModelCell,
    Project,
    ReviewRequest,
    RuleVersion,
    Run,
    RunInput,
)
from covlens.db.models.review import REQUEST_PENDING, REQUEST_REJECTED
from covlens.domain.types import (
    ApprovalScope,
    ChecklistStatus,
    Flag,
    MappingStatus,
    ReviewRequestKind,
    RuleStatus,
    Verdict,
)
from covlens.graph.intake_plan import plan_intake
from covlens.graph.model_rules import AUTHOR_PREFIX as MODEL_RULE_AUTHOR_PREFIX
from covlens.graph.review_core import ReviewFacts

# A rule nobody approved yet. `human_revised` counts: a person wrote it, but approval into
# long-term memory is a separate decision (D-32).
UNAPPROVED_STATUSES = (
    RuleStatus.PENDING_APPROVAL.value,
    RuleStatus.NEEDS_HUMAN.value,
    RuleStatus.HUMAN_REVISED.value,
)
PENDING_WHY = "pending_approval"
VERSION_CONFLICT_WHY = "version_conflict"


def _rejected_request(target: Any) -> Any:
    return exists().where(
        ReviewRequest.target_id == target,
        ReviewRequest.status == REQUEST_REJECTED,
    )


async def unapproved_rules(session: AsyncSession, rule_ids: list[uuid.UUID]) -> list[RuleVersion]:
    """Rules of this pass that are new: no live long-term approval and not rejected."""
    if not rule_ids:
        return []
    approved = exists().where(
        Approval.target_kind == "rule",
        Approval.target_id == RuleVersion.id,
        Approval.scope == ApprovalScope.LONG_TERM.value,
        Approval.revoked_reason.is_(None),
    )
    rows = await session.scalars(
        select(RuleVersion)
        .where(
            RuleVersion.id.in_(rule_ids),
            RuleVersion.status.in_(UNAPPROVED_STATUSES),
            ~approved,
            ~_rejected_request(RuleVersion.id),
            # A model assumption rule follows its mapping; the mapping request asks (D-43 (2)).
            ~RuleVersion.author.startswith(MODEL_RULE_AUTHOR_PREFIX),
        )
        .order_by(RuleVersion.created_at, RuleVersion.slot_key)
    )
    return list(rows)


async def proposed_mappings(
    session: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID
) -> list[CellMapping]:
    """The newest mapping per metric on this pass's model files, when it is still proposed."""
    rows = await session.scalars(
        select(CellMapping)
        .join(ModelCell, ModelCell.id == CellMapping.model_cell_id)
        .join(RunInput, RunInput.document_version_id == ModelCell.document_version_id)
        .where(RunInput.run_id == run_id, RunInput.input_set_id == input_set_id)
        .order_by(CellMapping.created_at.desc(), CellMapping.id)
    )
    newest: dict[str, CellMapping] = {}
    for mapping in rows:
        newest.setdefault(mapping.metric, mapping)
    rejected = {
        t
        for t in await session.scalars(
            select(ReviewRequest.target_id).where(
                ReviewRequest.kind == ReviewRequestKind.MAPPING.value,
                ReviewRequest.status == REQUEST_REJECTED,
            )
        )
    }
    return sorted(
        (
            m
            for m in newest.values()
            if m.status == MappingStatus.PROPOSED.value and m.id not in rejected
        ),
        key=lambda m: m.metric,
    )


async def pending_missing_types(
    session: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID
) -> list[ReviewRequest]:
    """Always-extract types no document had and nobody confirmed (D-43 (4))."""
    rows = await session.scalars(
        select(ReviewRequest).where(
            ReviewRequest.run_id == run_id,
            ReviewRequest.input_set_id == input_set_id,
            ReviewRequest.kind == ReviewRequestKind.MISSING_TYPE.value,
            ReviewRequest.status == REQUEST_PENDING,
        )
    )
    return list(rows)


async def read_facts(
    session: AsyncSession, *, run_id: uuid.UUID, input_set_id: uuid.UUID, rule_ids: list[uuid.UUID]
) -> ReviewFacts:
    project = await session.scalar(
        select(Project).join(Run, Run.project_id == Project.id).where(Run.id == run_id)
    )
    if project is None:
        raise LookupError(f"run {run_id} has no project")
    findings = (
        await session.execute(
            select(Finding.verdict, Finding.flags).where(
                Finding.run_id == run_id, Finding.input_set_id == input_set_id
            )
        )
    ).all()
    return ReviewFacts(
        unapproved_rules=len(await unapproved_rules(session, rule_ids)),
        proposed_mappings=len(await proposed_mappings(session, run_id, input_set_id)),
        pending_missing_types=len(await pending_missing_types(session, run_id, input_set_id)),
        non_normal_findings=sum(1 for verdict, _ in findings if verdict != Verdict.NORMAL.value),
        human_check_findings=sum(1 for _, flags in findings if Flag.HUMAN_CHECK.value in flags),
        auto_publish=project.auto_publish,
    )


async def _existing_targets(
    session: AsyncSession,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    kind: ReviewRequestKind | None,
) -> set[uuid.UUID]:
    query = select(ReviewRequest.target_id).where(
        ReviewRequest.run_id == run_id,
        ReviewRequest.input_set_id == input_set_id,
        ReviewRequest.target_id.is_not(None),
    )
    if kind is not None:
        query = query.where(ReviewRequest.kind == kind.value)
    return {t for t in await session.scalars(query) if t is not None}


async def ensure_requests(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    project_id: uuid.UUID,
    reference_date: Any,
    rule_ids: list[uuid.UUID],
) -> list[uuid.UUID]:
    """Add the requests this pass still lacks and return every pending one, oldest first.

    resolve_rules already wrote interpretation, rule-with-problem and missing-type requests;
    a target that has any request on this pass is never asked twice.
    """
    pending = REQUEST_PENDING
    asked = await _existing_targets(session, run_id, input_set_id, None)

    for rule in await unapproved_rules(session, rule_ids):
        if rule.id in asked:
            continue
        session.add(
            ReviewRequest(
                run_id=run_id,
                input_set_id=input_set_id,
                kind=ReviewRequestKind.RULE.value,
                target_id=rule.id,
                why=PENDING_WHY,
                options=None,
                impact={
                    "slot_key": rule.slot_key,
                    "evidence_ids": list(rule.evidence_ids),
                    "status": rule.status,
                },
                status=pending,
            )
        )
    for mapping in await proposed_mappings(session, run_id, input_set_id):
        if mapping.id in asked:
            continue
        session.add(
            ReviewRequest(
                run_id=run_id,
                input_set_id=input_set_id,
                kind=ReviewRequestKind.MAPPING.value,
                target_id=mapping.id,
                why=PENDING_WHY,
                options=None,
                impact={"metric": mapping.metric, "model_cell_id": str(mapping.model_cell_id)},
                status=pending,
            )
        )

    # Conflicts are read from the documents again (the same function intake used), so a
    # choice made on an earlier pass has already settled its document.
    plan = await plan_intake(session, project_id, reference_date, run_id=run_id)
    for conflict in plan.conflicts:
        if conflict.document_id in asked:
            continue
        versions = (
            await session.scalars(
                select(DocumentVersion).where(DocumentVersion.id.in_(conflict.version_ids))
            )
        ).all()
        session.add(
            ReviewRequest(
                run_id=run_id,
                input_set_id=input_set_id,
                kind=ReviewRequestKind.VERSION_CONFLICT.value,
                target_id=conflict.document_id,
                why=VERSION_CONFLICT_WHY,
                options=[
                    {
                        "value": str(v.id),
                        "label": v.version_label,
                        "preview": {
                            "valid_from": v.valid_from.isoformat() if v.valid_from else None,
                            "valid_to": v.valid_to.isoformat() if v.valid_to else None,
                        },
                    }
                    for v in sorted(
                        versions, key=lambda v: (v.valid_from or dt.date.min, str(v.id))
                    )
                ],
                impact={"document_id": str(conflict.document_id), "role": conflict.role},
                status=pending,
            )
        )
    await session.flush()
    rows = await session.scalars(
        select(ReviewRequest.id)
        .where(
            ReviewRequest.run_id == run_id,
            ReviewRequest.input_set_id == input_set_id,
            ReviewRequest.status == pending,
        )
        .order_by(ReviewRequest.created_at, ReviewRequest.id)
    )
    return list(rows)


async def ensure_checklist(
    session: AsyncSession, *, run_id: uuid.UUID, input_set_id: uuid.UUID
) -> int:
    """One unchecked item per finding row (SR-33). Returns the number of items on the pass."""
    have = set(
        await session.scalars(
            select(ChecklistItem.finding_id).where(
                ChecklistItem.run_id == run_id, ChecklistItem.input_set_id == input_set_id
            )
        )
    )
    finding_ids = list(
        await session.scalars(
            select(Finding.id)
            .where(Finding.run_id == run_id, Finding.input_set_id == input_set_id)
            .order_by(Finding.item_key)
        )
    )
    session.add_all(
        ChecklistItem(
            run_id=run_id,
            input_set_id=input_set_id,
            finding_id=fid,
            status=ChecklistStatus.UNCHECKED.value,
            note="",
        )
        for fid in finding_ids
        if fid not in have
    )
    await session.flush()
    return len(finding_ids)
