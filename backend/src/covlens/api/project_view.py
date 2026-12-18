"""Asset list and detail figures, all computed from rows (05 §3, 04 §2).

Every function takes a list of project ids and answers in a fixed number of queries, so the
list endpoint has no per-asset queries.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.rules_view import source_mapping
from covlens.api.run_view import current_counts, period_label, review_tallies
from covlens.api.schemas.common import Quantity
from covlens.api.schemas.projects import (
    AssetProfile,
    LatestRunBrief,
    ProjectDetail,
    ProjectSummary,
    RulesSummary,
)
from covlens.db.models.accounts import Project
from covlens.db.models.documents import (
    ActualSeries,
    CellMapping,
    Document,
    DocumentVersion,
)
from covlens.db.models.findings import Finding
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import Run
from covlens.db.models.runs import RunStep as RunStepRow
from covlens.domain.types import (
    AssetType,
    CheckCycle,
    Country,
    IngestStatus,
    Readiness,
    RunStatus,
    Strategy,
)

# A run in one of these states produced no usable test dates.
_NO_DATES = (RunStatus.FAILED, RunStatus.REJECTED, RunStatus.INVALIDATED)


@dataclass(frozen=True)
class ProjectFigures:
    document_count: int = 0
    documents_ready: int = 0
    rules_approved: int = 0
    rules_total: int = 0
    mappings_approved: int = 0
    mappings_total: int = 0
    review_pending: int = 0
    run_count: int = 0
    actuals_count: int = 0
    latest_actual_date: dt.date | None = None
    next_test_date: dt.date | None = None

    @property
    def readiness(self) -> Readiness:
        # Ready means a check has rules and mappings to work with and all of them are approved.
        complete = (
            self.rules_total > 0
            and self.mappings_total > 0
            and self.rules_approved == self.rules_total
            and self.mappings_approved == self.mappings_total
        )
        return Readiness.READY if complete else Readiness.PENDING


def _profile(p: Project) -> AssetProfile | None:
    if (
        p.asset_type is None
        or p.capacity_value is None
        or p.capacity_unit is None
        or p.strategy is None
        or p.country is None
    ):
        return None
    return AssetProfile(
        asset_type=AssetType(p.asset_type),
        capacity=Quantity(value=float(p.capacity_value), unit=p.capacity_unit),
        strategy=Strategy(p.strategy),
        country=Country(p.country),
    )


async def _count_by_project(db: AsyncSession, column_project: Any, *where: Any) -> dict[UUID, int]:
    rows = await db.execute(
        select(column_project, func.count()).where(*where).group_by(column_project)
    )
    return {pid: n for pid, n in rows.all()}


async def _documents(db: AsyncSession, ids: list[UUID]) -> tuple[dict[UUID, int], dict[UUID, int]]:
    count = await _count_by_project(db, Document.project_id, Document.project_id.in_(ids))
    # A document is indexed when its newest version finished ingest (04 §2.2 ingest_status).
    newest = (
        select(Document.project_id, DocumentVersion.ingest_status)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(Document.project_id.in_(ids))
        .ext(distinct_on(DocumentVersion.document_id))
        .order_by(
            DocumentVersion.document_id,
            DocumentVersion.created_at.desc(),
            DocumentVersion.id.desc(),
        )
        .subquery()
    )
    rows = await db.execute(
        select(newest.c.project_id, func.count())
        .where(newest.c.ingest_status == IngestStatus.DONE.value)
        .group_by(newest.c.project_id)
    )
    return count, {pid: n for pid, n in rows.all()}


async def approval_progress(
    db: AsyncSession, ids: list[UUID]
) -> tuple[dict[UUID, tuple[int, int]], dict[UUID, tuple[int, int]]]:
    """(approved, total) of the newest rule per slot and newest mapping per metric (04 §2.4).

    Rules without a formula are kept for the coverage record only and feed no calculation (D-54),
    so they are left out here, as the rules screen folds them away from the ones to confirm.
    A model assumption rule counts as approved when its mapping is (D-43 (2)).
    """
    newest_rules = (
        await db.execute(
            select(
                RuleVersion.project_id,
                RuleVersion.id,
                RuleVersion.formula_id,
                RuleVersion.author,
            )
            .where(RuleVersion.project_id.in_(ids))
            .ext(distinct_on(RuleVersion.project_id, RuleVersion.slot_key))
            .order_by(
                RuleVersion.project_id,
                RuleVersion.slot_key,
                RuleVersion.created_at.desc(),
                RuleVersion.id.desc(),
            )
        )
    ).all()
    rules = [
        (pid, source_mapping(author) or rid)
        for pid, rid, formula_id, author in newest_rules
        if formula_id
    ]
    mappings = (
        await db.execute(
            select(CellMapping.project_id, CellMapping.id)
            .where(CellMapping.project_id.in_(ids))
            .ext(distinct_on(CellMapping.project_id, CellMapping.metric))
            .order_by(
                CellMapping.project_id,
                CellMapping.metric,
                CellMapping.created_at.desc(),
                CellMapping.id.desc(),
            )
        )
    ).all()
    # Approvals revoked for a changed basis (SR-24) no longer count.
    approved = set(
        (
            await db.scalars(
                select(Approval.target_id).where(
                    Approval.target_id.in_([t for _, t in [*rules, *mappings]]),
                    Approval.revoked_reason.is_(None),
                )
            )
        ).all()
    )

    def progress(rows: list[tuple[UUID, UUID]]) -> dict[UUID, tuple[int, int]]:
        total: dict[UUID, int] = defaultdict(int)
        done: dict[UUID, int] = defaultdict(int)
        for pid, target in rows:
            total[pid] += 1
            done[pid] += target in approved
        return {pid: (done[pid], n) for pid, n in total.items()}

    return progress([(p, t) for p, t in rules]), progress([(p, t) for p, t in mappings])


async def _actuals(
    db: AsyncSession, ids: list[UUID]
) -> tuple[dict[UUID, int], dict[UUID, dt.date]]:
    rows = (
        await db.execute(
            select(
                Document.project_id,
                func.count(func.distinct(ActualSeries.document_version_id)),
                func.max(ActualSeries.ts),
            )
            .join(DocumentVersion, DocumentVersion.id == ActualSeries.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Document.project_id.in_(ids))
            .group_by(Document.project_id)
        )
    ).all()
    # Series timestamps are UTC (root CLAUDE.md), so the date is the UTC date.
    return (
        {pid: n for pid, n, _ in rows},
        {pid: ts.astimezone(dt.UTC).date() for pid, _, ts in rows if ts is not None},
    )


async def _next_test_dates(
    db: AsyncSession, latest: dict[UUID, LatestRunBrief], today: dt.date
) -> dict[UUID, dt.date]:
    """Earliest future `findings.next_test_date` of each asset's latest run; nothing is guessed."""
    runs = {b.id: pid for pid, b in latest.items() if b.status not in _NO_DATES}
    if not runs:
        return {}
    rows = await db.execute(
        select(Finding.run_id, func.min(Finding.next_test_date))
        .where(Finding.run_id.in_(runs), Finding.next_test_date >= today)
        .group_by(Finding.run_id)
    )
    return {runs[run_id]: day for run_id, day in rows.all() if day is not None}


async def figures_for(
    db: AsyncSession, ids: list[UUID], latest: dict[UUID, LatestRunBrief], today: dt.date
) -> dict[UUID, ProjectFigures]:
    if not ids:
        return {}
    doc_count, doc_ready = await _documents(db, ids)
    rules, mappings = await approval_progress(db, ids)
    actual_count, actual_date = await _actuals(db, ids)
    run_count = await _count_by_project(db, Run.project_id, Run.project_id.in_(ids))
    pending = await _count_by_project(
        db, Run.project_id, Run.project_id.in_(ids), Run.status == RunStatus.WAITING_REVIEW.value
    )
    next_dates = await _next_test_dates(db, latest, today)
    return {
        pid: ProjectFigures(
            document_count=doc_count.get(pid, 0),
            documents_ready=doc_ready.get(pid, 0),
            rules_approved=rules.get(pid, (0, 0))[0],
            rules_total=rules.get(pid, (0, 0))[1],
            mappings_approved=mappings.get(pid, (0, 0))[0],
            mappings_total=mappings.get(pid, (0, 0))[1],
            review_pending=pending.get(pid, 0),
            run_count=run_count.get(pid, 0),
            actuals_count=actual_count.get(pid, 0),
            latest_actual_date=actual_date.get(pid),
            next_test_date=next_dates.get(pid),
        )
        for pid in ids
    }


async def latest_runs(db: AsyncSession, project_ids: list[UUID]) -> dict[UUID, LatestRunBrief]:
    if not project_ids:
        return {}
    runs = (
        await db.scalars(
            select(Run)
            .where(Run.project_id.in_(project_ids))
            .ext(distinct_on(Run.project_id))
            .order_by(Run.project_id, Run.created_at.desc(), Run.id.desc())
        )
    ).all()
    # Runs have no updated_at column; the latest step activity is the best signal (04 §2.3).
    touched = {
        row.run_id: row.touched
        for row in (
            await db.execute(
                select(
                    RunStepRow.run_id,
                    func.max(func.coalesce(RunStepRow.ended_at, RunStepRow.started_at)).label(
                        "touched"
                    ),
                )
                .where(RunStepRow.run_id.in_([r.id for r in runs]))
                .group_by(RunStepRow.run_id)
            )
        ).all()
    }
    counts = await current_counts(db, list(runs)) if runs else {}
    tallies = await review_tallies(db, list(runs)) if runs else {}
    out: dict[UUID, LatestRunBrief] = {}
    for run in runs:
        updated = max(run.created_at, touched.get(run.id) or run.created_at)
        out[run.project_id] = LatestRunBrief(
            id=run.id,
            run_no=run.run_no,
            status=run.status,
            period_start=run.period_start,
            period_end=run.period_end,
            updated_at=updated,
            period_label=period_label(run.period_start, run.period_end),
            counts=counts[run.id],
            created_at=run.created_at,
            review_tally=tallies[run.id],
        )
    return out


def summary_of(p: Project, latest: LatestRunBrief | None, f: ProjectFigures) -> ProjectSummary:
    return ProjectSummary(
        id=p.id,
        code=p.code,
        name=p.name,
        language=p.language,
        latest_run=latest,
        profile=_profile(p),
        readiness=f.readiness,
        review_pending=f.review_pending,
        next_test_date=f.next_test_date,
        latest_actual_date=f.latest_actual_date,
        archived=p.archived,
    )


def detail_of(p: Project, latest: LatestRunBrief | None, f: ProjectFigures) -> ProjectDetail:
    return ProjectDetail(
        **summary_of(p, latest, f).model_dump(),
        auto_publish=p.auto_publish,
        document_count=f.document_count,
        documents_ready=f.documents_ready,
        rules_summary=RulesSummary(
            extracted=f.rules_total > 0,
            rules_approved=f.rules_approved,
            rules_total=f.rules_total,
            mappings_approved=f.mappings_approved,
            mappings_total=f.mappings_total,
        ),
        actuals_count=f.actuals_count,
        run_count=f.run_count,
        timezone=p.timezone,
        description=p.description,
        owner=p.owner,
        reviewer=p.reviewer,
        check_cycle=CheckCycle(p.check_cycle),
    )
