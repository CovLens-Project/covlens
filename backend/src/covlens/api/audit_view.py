"""Analysis history feed and run audit built from rows (05 §2.9, 04 §2.7).

The feed is one `UNION ALL` over the tables that record something happening, so ordering,
paging and `total` are exact and the query count does not depend on the number of rows.
`summary` is an event code (`run.created`, `rule.approved`, an `audit_events.event` value);
the screen turns it into words. Nothing here reads prompts or document text.

Gaps (no stored source, so no row): when a document finished indexing (`document_versions`
keeps the status but no time), and when an approval was revoked (`approvals` keeps the reason
and the approval time only; a revoked approval is listed once as `rule.revoked` at that time).
"""

import datetime as dt
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Select,
    String,
    Text,
    and_,
    case,
    cast,
    func,
    literal,
    null,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import UUID as PgUuid
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.run_view import rule_version_numbers
from covlens.api.schemas.audit import (
    AuditEvent as AuditEventOut,
)
from covlens.api.schemas.audit import (
    AuditResponse,
    HistoryItem,
    InputSetAudit,
    LlmCallSummary,
    RunLink,
)
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import CellMapping, Document, DocumentVersion
from covlens.db.models.findings import Finding
from covlens.db.models.records import AuditEvent, LlmCall
from covlens.db.models.review import Publication, ReviewDecision
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import Run, RunInputExclusion, RunStep
from covlens.db.models.runs import RunInput as RunInputRow
from covlens.domain.types import HistoryKind, RunStatus, StepStatus

AGENT = "agent"


def _uuid_null() -> Any:
    return cast(null(), PgUuid(as_uuid=True))


def _row(
    *,
    at: Any,
    kind: HistoryKind | Any,
    summary: Any,
    actor: Any,
    ref: Any,
    run_id: Any,
    project_id: Any,
    rule_version_id: Any = None,
) -> Any:
    """One feed row; every source returns the same columns, in this order."""
    return (
        at.label("at"),
        (literal(kind.value, type_=String) if isinstance(kind, HistoryKind) else kind).label(
            "kind"
        ),
        summary.label("summary"),
        actor.label("actor"),
        cast(ref, Text).label("ref"),
        run_id.label("run_id"),
        project_id.label("project_id"),
        (rule_version_id if rule_version_id is not None else _uuid_null()).label("rule_version_id"),
    )


def _text(value: str) -> Any:
    return literal(value, type_=Text)


def _sources() -> list[Select[Any]]:
    decisions = select(
        *_row(
            at=ReviewDecision.created_at,
            kind=HistoryKind.DECISION,
            summary=_text("review.") + ReviewDecision.action,
            actor=cast(ReviewDecision.reviewer_id, Text),
            ref=ReviewDecision.id,
            run_id=ReviewDecision.run_id,
            project_id=Run.project_id,
        )
    ).join(Run, Run.id == ReviewDecision.run_id)

    publications = select(
        *_row(
            at=Publication.published_at,
            kind=HistoryKind.DECISION,
            summary=_text("report.published"),
            # `auto` is the auto-publish policy acting, not a person.
            actor=case(
                (Publication.published_by == "auto", _text(AGENT)), else_=Publication.published_by
            ),
            ref=Publication.id,
            run_id=Publication.run_id,
            project_id=Run.project_id,
        )
    ).join(Run, Run.id == Publication.run_id)

    # Asset events (`project.*`) are data changes; other events belong to a run's decisions.
    is_project_event = AuditEvent.event.like("project.%")
    events = (
        select(
            *_row(
                at=AuditEvent.at,
                kind=case(
                    (is_project_event, literal(HistoryKind.DATA.value, type_=String)),
                    else_=literal(HistoryKind.DECISION.value, type_=String),
                ),
                summary=AuditEvent.event,
                actor=AuditEvent.actor,
                ref=AuditEvent.id,
                run_id=AuditEvent.run_id,
                project_id=func.coalesce(Run.project_id, Project.id),
            )
        )
        .outerjoin(Run, Run.id == AuditEvent.run_id)
        .outerjoin(Project, and_(is_project_event, cast(Project.id, Text) == AuditEvent.target))
    )

    proposed = select(
        *_row(
            at=RuleVersion.created_at,
            kind=HistoryKind.RULE,
            summary=_text("rule.proposed"),
            actor=case(
                (RuleVersion.author.like("user:%"), func.substr(RuleVersion.author, 6)),
                else_=_text(AGENT),
            ),
            ref=RuleVersion.id,
            run_id=RuleVersion.run_id,
            project_id=RuleVersion.project_id,
            rule_version_id=RuleVersion.id,
        )
    )

    approvals = (
        select(
            *_row(
                at=Approval.approved_at,
                kind=HistoryKind.RULE,
                summary=case(
                    (
                        Approval.revoked_reason.is_not(None),
                        Approval.target_kind + _text(".revoked"),
                    ),
                    else_=Approval.target_kind + _text(".approved"),
                ),
                actor=cast(Approval.approved_by, Text),
                ref=Approval.id,
                run_id=Approval.run_id,
                project_id=func.coalesce(
                    RuleVersion.project_id, CellMapping.project_id, Run.project_id
                ),
                rule_version_id=RuleVersion.id,
            )
        )
        .outerjoin(
            RuleVersion, and_(Approval.target_kind == "rule", RuleVersion.id == Approval.target_id)
        )
        .outerjoin(
            CellMapping,
            and_(Approval.target_kind == "mapping", CellMapping.id == Approval.target_id),
        )
        .outerjoin(Run, Run.id == Approval.run_id)
    )

    created = select(
        *_row(
            at=Run.created_at,
            kind=HistoryKind.RUN,
            summary=_text("run.created"),
            actor=cast(Run.requested_by, Text),
            ref=Run.id,
            run_id=Run.id,
            project_id=Run.project_id,
        )
    )

    # A run is complete when its publish node is done; a failed node ends the run's progress.
    outcome = case(
        (RunStep.status == StepStatus.FAILED.value, _text("run.failed")),
        else_=_text("run.completed"),
    )
    steps = (
        select(
            *_row(
                at=func.coalesce(RunStep.ended_at, RunStep.started_at, RunStep.created_at),
                kind=HistoryKind.RUN,
                summary=outcome,
                actor=_text(AGENT),
                ref=RunStep.id,
                run_id=RunStep.run_id,
                project_id=Run.project_id,
            )
        )
        .join(Run, Run.id == RunStep.run_id)
        .where(
            (RunStep.status == StepStatus.FAILED.value)
            | ((RunStep.node == "publish") & (RunStep.status == StepStatus.DONE.value))
        )
    )

    documents = select(
        *_row(
            at=DocumentVersion.created_at,
            kind=HistoryKind.DATA,
            summary=_text("document.registered"),
            actor=func.coalesce(cast(DocumentVersion.uploaded_by, Text), _text(AGENT)),
            ref=DocumentVersion.id,
            run_id=_uuid_null(),
            project_id=Document.project_id,
        )
    ).join(Document, Document.id == DocumentVersion.document_id)
    return [decisions, publications, events, proposed, approvals, created, steps, documents]


async def history(
    db: AsyncSession,
    *,
    project_id: UUID | None,
    start: dt.date | None,
    end: dt.date | None,
    limit: int,
    offset: int,
) -> tuple[list[HistoryItem], int]:
    feed = union_all(*_sources()).subquery("feed")
    where = []
    if project_id is not None:
        where.append(feed.c.project_id == project_id)
    if start is not None:
        where.append(feed.c.at >= dt.datetime.combine(start, dt.time.min, tzinfo=dt.UTC))
    if end is not None:  # inclusive day
        where.append(
            feed.c.at < dt.datetime.combine(end + dt.timedelta(days=1), dt.time.min, tzinfo=dt.UTC)
        )
    total = await db.scalar(select(func.count()).select_from(feed).where(*where)) or 0
    rows = (
        await db.execute(
            select(feed)
            .where(*where)
            .order_by(feed.c.at.desc(), feed.c.ref.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    if not rows:
        return [], total

    run_nos: dict[UUID, str] = {}
    run_ids = {r.run_id for r in rows if r.run_id is not None}
    if run_ids:
        found = await db.execute(select(Run.id, Run.run_no).where(Run.id.in_(run_ids)))
        run_nos = {rid: no for rid, no in found.all()}

    user_ids: set[UUID] = set()
    for r in rows:
        try:
            user_ids.add(UUID(r.actor))
        except ValueError:
            continue  # "agent"
    names: dict[str, str] = {}
    if user_ids:
        named = await db.execute(select(User.id, User.display_name).where(User.id.in_(user_ids)))
        names = {str(uid): name for uid, name in named.all()}

    numbers = await rule_version_numbers(db, {r.rule_version_id for r in rows if r.rule_version_id})
    return [
        HistoryItem(
            at=r.at,
            kind=HistoryKind(r.kind),
            run_id=r.run_id,
            run_no=run_nos.get(r.run_id) if r.run_id else None,
            project_id=r.project_id,
            actor=r.actor,
            summary=r.summary,
            actor_name=names.get(r.actor),
            rule_version_label=f"v{numbers[r.rule_version_id]}" if r.rule_version_id else None,
        )
        for r in rows
    ], total


# --- audit of one run ---------------------------------------------------------------------


async def run_audit(db: AsyncSession, run: Run) -> AuditResponse:
    events = (
        await db.scalars(
            select(AuditEvent)
            .where(AuditEvent.run_id == run.id)
            .order_by(AuditEvent.at, AuditEvent.id)
        )
    ).all()

    inputs = (
        await db.execute(
            select(
                RunInputRow.input_set_id,
                RunInputRow.previous_input_set_id,
                RunInputRow.created_at,
                RunInputRow.role,
                RunInputRow.document_version_id,
                RunInputRow.sha256,
                Document.title,
                DocumentVersion.version_label,
            )
            .join(DocumentVersion, DocumentVersion.id == RunInputRow.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(RunInputRow.run_id == run.id)
            .order_by(RunInputRow.created_at, Document.role, Document.title, RunInputRow.id)
        )
    ).all()
    exclusions = (
        await db.execute(
            select(
                RunInputExclusion.input_set_id,
                RunInputExclusion.document_version_id,
                RunInputExclusion.reason,
                Document.title,
                DocumentVersion.version_label,
            )
            .join(DocumentVersion, DocumentVersion.id == RunInputExclusion.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(RunInputExclusion.run_id == run.id)
            .order_by(Document.title, DocumentVersion.version_label)
        )
    ).all()
    sets: dict[UUID, dict[str, Any]] = {}
    for r in inputs:
        entry = sets.setdefault(
            r.input_set_id,
            {"previous": r.previous_input_set_id, "at": r.created_at, "inputs": []},
        )
        entry["at"] = min(entry["at"], r.created_at)
        entry["inputs"].append(
            {
                "role": r.role,
                "title": r.title,
                "version_label": r.version_label,
                "document_version_id": str(r.document_version_id),
                "sha256": r.sha256,
                "excluded": False,
            }
        )
    for x in exclusions:
        if x.input_set_id in sets:  # an exclusion with no pinned input has no round to join
            sets[x.input_set_id]["inputs"].append(
                {
                    "title": x.title,
                    "version_label": x.version_label,
                    "document_version_id": str(x.document_version_id),
                    "excluded": True,
                    "reason": x.reason,
                }
            )

    pinned = (
        await db.scalars(
            select(Finding.rule_version_id)
            .where(Finding.run_id == run.id, Finding.rule_version_id.is_not(None))
            .union(select(RuleVersion.id).where(RuleVersion.run_id == run.id))
        )
    ).all()

    calls = (
        await db.execute(
            select(
                LlmCall.task,
                func.coalesce(LlmCall.model, LlmCall.requested_model).label("model"),
                func.count(),
                func.coalesce(func.sum(LlmCall.input_tokens), 0),
                func.coalesce(func.sum(LlmCall.output_tokens), 0),
                func.coalesce(func.sum(LlmCall.cost_usd), 0),
            )
            .where(LlmCall.run_id == run.id)
            .group_by(LlmCall.task, func.coalesce(LlmCall.model, LlmCall.requested_model))
            .order_by(LlmCall.task, "model")
        )
    ).all()

    neighbours = (
        await db.execute(
            select(Run.id, Run.run_no, Run.status, Run.parent_run_id, Run.created_at).where(
                (Run.id == run.parent_run_id) | (Run.parent_run_id == run.id)
            )
        )
    ).all()
    previous = next((n for n in neighbours if n.id == run.parent_run_id), None)
    following = sorted(
        (n for n in neighbours if n.parent_run_id == run.id), key=lambda n: (n.created_at, n.id)
    )

    ordered = sorted(sets.items(), key=lambda kv: (kv[1]["at"], str(kv[0])))
    return AuditResponse(
        run_id=run.id,
        events=[
            AuditEventOut(
                at=e.at,
                actor=e.actor,
                event=e.event,
                target=e.target,
                data=e.data if isinstance(e.data, dict) else {},
            )
            for e in events
        ],
        input_sets=[
            InputSetAudit(
                input_set_id=key,
                previous_input_set_id=value["previous"],
                inputs=value["inputs"],
            )
            for key, value in ordered
        ],
        rule_version_ids=sorted(set(pinned), key=str),
        llm_calls=[
            LlmCallSummary(
                task=task,
                model=model,
                calls=n,
                input_tokens=int(tin),
                output_tokens=int(tout),
                cost_usd=float(cost),
            )
            for task, model, n, tin, tout, cost in calls
        ],
        previous_run=RunLink(
            id=previous.id, run_no=previous.run_no, status=RunStatus(previous.status)
        )
        if previous
        else None,
        next_run=RunLink(
            id=following[0].id, run_no=following[0].run_no, status=RunStatus(following[0].status)
        )
        if following
        else None,
    )
