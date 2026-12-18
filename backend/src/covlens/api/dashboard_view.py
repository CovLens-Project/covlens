"""Dashboard figures and the checks still to be received, computed from rows (05 §2.1, D-35).

Every function answers in a fixed number of queries, however many assets and runs exist.
"""

import datetime as dt
import logging
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID
from zoneinfo import ZoneInfoNotFoundError

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.errors import ApiError
from covlens.api.project_view import (
    ProjectFigures,
    approval_progress,
    figures_for,
    latest_runs,
    summary_of,
)
from covlens.api.run_view import NO_DATES, finding_rows_from, finding_select, run_summaries
from covlens.api.schemas.common import Period, ProjectRef
from covlens.api.schemas.dashboard import (
    AttentionFinding,
    DashboardKpis,
    DashboardResponse,
    DueCheck,
    PeriodOption,
    RecentRun,
    TodoItem,
)
from covlens.db.models.accounts import Project
from covlens.db.models.documents import Document, DocumentVersion
from covlens.db.models.findings import Finding
from covlens.db.models.review import FollowUp, Publication
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import Run
from covlens.domain.periods import CheckPeriod, due_periods, parse_period_key, period_containing
from covlens.domain.types import (
    CheckCycle,
    CheckReason,
    DocumentRole,
    FollowUpStatus,
    IngestStatus,
    Readiness,
    RunStatus,
    TodoKind,
    TodoTask,
    Verdict,
)

logger = logging.getLogger(__name__)

RECENT_RUNS = 5
INVALID_PERIOD = "INVALID_PERIOD"
_CYCLES = (CheckCycle.QUARTERLY.value, CheckCycle.SEMIANNUAL.value)
_NO_DATES = [s.value for s in NO_DATES]


@dataclass(frozen=True)
class DueItem:
    project: Project
    tz: str
    period: CheckPeriod
    test_date: dt.date | None


def _ref(p: Project) -> ProjectRef:
    return ProjectRef(id=str(p.id), code=p.code, name=p.name)


def _current_round() -> ColumnElement[bool]:
    return (Run.id == Finding.run_id) & (Run.current_input_set_id == Finding.input_set_id)


def _shown_runs(in_period: list[ColumnElement[bool]]) -> Select[UUID]:
    """Each asset's newest usable run, in the chosen period or over all periods.

    Verdict figures read only these runs: earlier runs of the same asset (re-runs, or runs for a
    period a day apart) would count the same findings again (project lead's choice 2026-12-18).
    """
    return (
        select(Run.id)
        .where(Run.status.not_in(_NO_DATES), *in_period)
        .ext(distinct_on(Run.project_id))
        .order_by(Run.project_id, Run.created_at.desc(), Run.id)
    )


# --- checks still to be received ----------------------------------------------------------


async def due_items(
    db: AsyncSession, now: dt.datetime, project_id: UUID | None = None
) -> list[DueItem]:
    """Ended periods without a run, from the one holding an asset's first rule approval (D-35)."""
    query = select(Project).where(Project.archived.is_(False), Project.check_cycle.in_(_CYCLES))
    if project_id is not None:
        query = query.where(Project.id == project_id)
    projects = list((await db.scalars(query)).all())
    if not projects:
        return []
    ids = [p.id for p in projects]
    rules, mappings = await approval_progress(db, ids)
    ready = [
        p
        for p in projects
        if _figures(rules.get(p.id), mappings.get(p.id)).readiness is Readiness.READY
    ]
    if not ready:
        return []
    ids = [p.id for p in ready]
    first = dict(
        (
            await db.execute(
                select(RuleVersion.project_id, func.min(Approval.approved_at))
                .join(RuleVersion, RuleVersion.id == Approval.target_id)
                .where(
                    Approval.target_kind == "rule",
                    Approval.revoked_reason.is_(None),
                    RuleVersion.project_id.in_(ids),
                )
                .group_by(RuleVersion.project_id)
            )
        ).all()
    )
    taken = {
        (pid, start, end)
        for pid, start, end in (
            await db.execute(
                select(Run.project_id, Run.period_start, Run.period_end).where(
                    Run.project_id.in_(ids), Run.status != RunStatus.INVALIDATED.value
                )
            )
        ).all()
    }
    dates: dict[UUID, list[dt.date]] = defaultdict(list)
    for pid, day in (
        await db.execute(
            select(Run.project_id, Finding.next_test_date)
            .select_from(Finding)
            .join(Run, _current_round())
            .where(
                Run.project_id.in_(ids),
                Run.status.not_in(_NO_DATES),
                Finding.next_test_date.is_not(None),
            )
            .distinct()
        )
    ).all():
        if day is not None:
            dates[pid].append(day)

    out: list[DueItem] = []
    for p in ready:
        if p.id not in first:
            continue
        tz = p.timezone or "UTC"
        try:
            periods = due_periods(CheckCycle(p.check_cycle), tz, first[p.id], now)
        except (ZoneInfoNotFoundError, ValueError):
            # One bad time zone must not take the whole list down; the id is enough to find it.
            logger.warning("asset skipped: unknown time zone", extra={"project_id": str(p.id)})
            continue
        for period in periods:
            if (p.id, period.start, period.end) in taken:
                continue
            inside = [d for d in dates[p.id] if period.start <= d <= period.end]
            out.append(DueItem(p, tz, period, min(inside) if inside else None))
    return sorted(out, key=lambda i: (i.period.start, i.period.end, i.project.code))


def _figures(rules: tuple[int, int] | None, mappings: tuple[int, int] | None) -> ProjectFigures:
    r, m = rules or (0, 0), mappings or (0, 0)
    return ProjectFigures(
        rules_approved=r[0], rules_total=r[1], mappings_approved=m[0], mappings_total=m[1]
    )


def due_checks_of(items: list[DueItem]) -> list[DueCheck]:
    return [
        DueCheck(
            project=_ref(i.project),
            period_label=i.period.key,
            period=Period(start=i.period.start, end=i.period.end, tz=i.tz),
            test_date=i.test_date,
        )
        for i in items
    ]


# --- todos --------------------------------------------------------------------------------


async def _todos(db: AsyncSession, projects: list[Project], today: dt.date) -> list[TodoItem]:
    if not projects:
        return []
    by_id = {p.id: p for p in projects}
    ids = list(by_id)

    latest_version = (
        select(Publication.run_id, func.max(Publication.version).label("version"))
        .group_by(Publication.run_id)
        .subquery()
    )
    follow_rows = (
        await db.execute(
            select(FollowUp, Run.run_no, Run.project_id, latest_version.c.version)
            .join(Run, Run.id == FollowUp.run_id)
            .outerjoin(latest_version, latest_version.c.run_id == Run.id)
            .where(FollowUp.status == FollowUpStatus.OPEN.value, Run.project_id.in_(ids))
        )
    ).all()
    follow_ups = [
        TodoItem(
            kind=TodoKind.DECISION,
            task=TodoTask.FOLLOW_UP,
            project=_ref(by_id[pid]),
            count=1,
            title=f.title,
            report=f"{run_no} v{version}" if version is not None else run_no,
            owner=f.owner,
            due=f.due_date,
            overdue=f.due_date is not None and f.due_date < today,
        )
        for f, run_no, pid, version in follow_rows
    ]
    follow_ups.sort(key=lambda t: (t.due is None, t.due or dt.date.max, t.project.code, t.title))

    newest = (
        select(Document.project_id, Document.role, DocumentVersion.ingest_status)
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
    failed: dict[UUID, int] = defaultdict(int)
    indexed_contracts: set[UUID] = set()
    for pid, role, status, n in (
        await db.execute(
            select(
                newest.c.project_id, newest.c.role, newest.c.ingest_status, func.count()
            ).group_by(newest.c.project_id, newest.c.role, newest.c.ingest_status)
        )
    ).all():
        if status == IngestStatus.FAILED.value:
            failed[pid] += n
        elif status == IngestStatus.DONE.value and role == DocumentRole.CONTRACT.value:
            indexed_contracts.add(pid)
    rules, mappings = await approval_progress(db, ids)

    decisions = [
        TodoItem(
            kind=TodoKind.DECISION,
            task=TodoTask.FAILED_DOCUMENTS,
            project=_ref(by_id[pid]),
            count=n,
        )
        for pid, n in sorted(failed.items(), key=lambda kv: by_id[kv[0]].code)
    ]
    prep: list[TodoItem] = []
    for p in sorted(projects, key=lambda p: p.code):
        rule_done, rule_total = rules.get(p.id, (0, 0))
        map_done, map_total = mappings.get(p.id, (0, 0))
        steps = (
            (TodoTask.RULE_EXTRACTION, 1 if rule_total == 0 and p.id in indexed_contracts else 0),
            (TodoTask.RULE_APPROVAL, rule_total - rule_done),
            (TodoTask.MAPPING_APPROVAL, map_total - map_done),
        )
        prep += [
            TodoItem(kind=TodoKind.PREP, task=task, project=_ref(p), count=n)
            for task, n in steps
            if n > 0
        ]
    return [*follow_ups, *decisions, *prep]


# --- findings that need a look -------------------------------------------------------------

# Verdict order of the list: the grades of 02 §4 from the most serious, nothing else ranks them.
_ATTENTION_ORDER = (Verdict.SUSPECTED_BREACH, Verdict.CAUTION, Verdict.UNDETERMINABLE)


async def _attention_findings(
    db: AsyncSession, projects: list[Project], in_period: list[ColumnElement[bool]]
) -> list[AttentionFinding]:
    """Non-normal findings of each asset's newest usable run, current round."""
    if not projects:
        return []
    by_id = {p.id: p for p in projects}
    newest = _shown_runs(in_period).where(Run.project_id.in_(list(by_id))).subquery()
    rows = (
        await db.execute(
            finding_select()
            .add_columns(Run.run_no, Run.project_id, Run.period_start, Run.period_end)
            .where(
                Finding.run_id.in_(select(newest.c.id)),
                Run.current_input_set_id == Finding.input_set_id,
                Finding.verdict.in_([v.value for v in _ATTENTION_ORDER]),
            )
        )
    ).all()
    rank = {v.value: n for n, v in enumerate(_ATTENTION_ORDER)}
    ordered = sorted(
        rows,
        key=lambda r: (rank[r[0].verdict], by_id[r.project_id].code, r.period_start, r[0].item_key),
    )
    summaries = finding_rows_from([tuple(r[:4]) for r in ordered])
    return [
        AttentionFinding(
            finding=summary,
            project=_ref(by_id[r.project_id]),
            run_no=r.run_no,
            period_label=CheckPeriod(r.period_start, r.period_end).key,
        )
        for summary, r in zip(summaries, ordered, strict=True)
    ]


# --- dashboard ----------------------------------------------------------------------------


def parse_period(key: str | None) -> CheckPeriod | None:
    if key is None:
        return None
    period = parse_period_key(key)
    if period is None:
        raise ApiError(
            422, INVALID_PERIOD, "Period must look like 2026 Q1, 2026 H2 or 2026-04-01/2027-03-31"
        )
    return period


async def build_dashboard(
    db: AsyncSession, now: dt.datetime, period_key: str | None
) -> DashboardResponse:
    chosen = parse_period(period_key)
    in_period = []
    if chosen is not None:
        in_period = [Run.period_start == chosen.start, Run.period_end == chosen.end]

    projects = list(
        (
            await db.scalars(
                select(Project).where(Project.archived.is_(False)).order_by(Project.code)
            )
        ).all()
    )

    run_periods = (await db.execute(select(Run.period_start, Run.period_end).distinct())).all()
    due = await due_items(db, now)
    options: dict[str, CheckPeriod] = {
        p.key: p
        for p in [
            *(CheckPeriod(s, e) for s, e in run_periods),
            period_containing(now.date(), CheckCycle.QUARTERLY),
            *(i.period for i in due),
        ]
    }
    periods = [
        PeriodOption(key=k, label=k)
        for k, _ in sorted(options.items(), key=lambda kv: (kv[1].start, kv[1].end), reverse=True)
    ]

    status_counts = {
        RunStatus(status): n
        for status, n in (
            await db.execute(
                select(Run.status, func.count()).where(*in_period).group_by(Run.status)
            )
        ).all()
    }
    shown = _shown_runs(in_period)
    verdicts = {
        Verdict(v): n
        for v, n in (
            await db.execute(
                select(Finding.verdict, func.count())
                .join(Run, _current_round())
                .where(Run.id.in_(shown.scalar_subquery()))
                .group_by(Finding.verdict)
            )
        ).all()
    }
    risky_ids = set(
        (
            await db.scalars(
                select(Run.project_id)
                .select_from(Finding)
                .join(Run, _current_round())
                .where(
                    Run.id.in_(shown.scalar_subquery()),
                    Finding.verdict.in_(
                        [Verdict.SUSPECTED_BREACH.value, Verdict.UNDETERMINABLE.value]
                    ),
                )
                .distinct()
            )
        ).all()
    )
    risky = [p for p in projects if p.id in risky_ids]
    latest = await latest_runs(db, [p.id for p in risky])
    figures = await figures_for(db, [p.id for p in risky], latest, now.date())

    recent = list(
        (
            await db.scalars(
                select(Run)
                # A replaced run is history, not a recent check; the reason may be blank.
                .where(Run.status != RunStatus.INVALIDATED.value, *in_period)
                .order_by(Run.created_at.desc(), Run.id.desc())
                .limit(RECENT_RUNS)
            )
        ).all()
    )
    versions = dict(
        (
            await db.execute(
                select(Publication.run_id, func.max(Publication.version))
                .where(Publication.run_id.in_([r.id for r in recent]))
                .group_by(Publication.run_id)
            )
        ).all()
    )
    summaries = await run_summaries(db, recent)

    due_here = [i for i in due if chosen is None or i.period == chosen]
    started = sum(n for s, n in status_counts.items() if s is not RunStatus.INVALIDATED)
    return DashboardResponse(
        periods=periods,
        period=chosen.key if chosen is not None else None,
        kpis=DashboardKpis(
            assets=len(projects),
            checks_done=status_counts.get(RunStatus.PUBLISHED, 0),
            checks_total=started + len(due_here),
            suspected_breach=verdicts.get(Verdict.SUSPECTED_BREACH, 0),
            caution=verdicts.get(Verdict.CAUTION, 0),
            undeterminable=verdicts.get(Verdict.UNDETERMINABLE, 0),
            review_pending=status_counts.get(RunStatus.WAITING_REVIEW, 0),
        ),
        status_counts=status_counts,
        todos=await _todos(db, projects, now.date()),
        attention_findings=await _attention_findings(db, projects, in_period),
        risky_assets=[summary_of(p, latest.get(p.id), figures[p.id]) for p in risky],
        recent_runs=[
            RecentRun(
                run=s,
                period_label=CheckPeriod(r.period_start, r.period_end).key,
                reason=CheckReason(r.reason) if r.reason is not None else None,
                report_version=versions.get(r.id),
            )
            for r, s in zip(recent, summaries, strict=True)
        ],
        refreshed_at=now,
    )
