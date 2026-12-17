"""Run, finding and report responses built from rows (05 §2.4, 04 §2.3, §2.5, §2.6).

Every list function answers in a fixed number of queries, however many rows it returns.
Figures are counted from the database and nothing is filled in by guessing: a field with no
stored source stays empty (see the notes on `period_label`, `warnings` and `excluded_items`).
"""

import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import ColumnElement, any_, exists, func, literal, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from covlens.api.schemas.common import ClauseEvidence, Evidence, Period, ProjectRef
from covlens.api.schemas.findings import (
    CalcInput,
    CalcRecord,
    Compliance,
    Consistency,
    Deviation,
    Explanation,
    FindingDetail,
    FindingRow,
    Hypothesis,
    InterpretationResult,
)
from covlens.api.schemas.reports import ReportListItem
from covlens.api.schemas.runs import (
    ExcludedItem,
    ReviewTally,
    RunCounts,
    RunDetail,
    RunExclusion,
    RunInput,
    RunStep,
    RunSummary,
)
from covlens.db.models import findings as fm
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Clause, ClauseTranslation, Document, DocumentVersion
from covlens.db.models.findings import Finding
from covlens.db.models.review import (
    REQUEST_PENDING,
    ChecklistItem,
    Publication,
    ReportDraft,
    ReviewRequest,
)
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import Run, RunInputExclusion
from covlens.db.models.runs import RunInput as RunInputRow
from covlens.db.models.runs import RunStep as RunStepRow
from covlens.domain.config import load_clause_types, load_project
from covlens.domain.periods import CheckPeriod
from covlens.domain.types import ChecklistStatus, Flag, RunStatus, TranslationStatus, Verdict
from covlens.ingest.translate import TARGET_LANG, current_prompt_version
from covlens.tools.search import InvalidEvidenceIdError, parse_evidence_id

# A run in one of these states produced no usable test dates (same rule as the asset list).
NO_DATES = (RunStatus.FAILED, RunStatus.REJECTED, RunStatus.INVALIDATED)
_EVIDENCE = TypeAdapter(list[Evidence])


async def _evidence(db: AsyncSession, stored: list[Any]) -> list[Evidence]:
    """Evidence as stored, with each clause's Korean translation read as it is now.

    compare snapshots the translation it found; a clause translated (or failed) after that run
    would otherwise stay "pending" on every screen. Only the stored translation row is read.
    """
    items = _EVIDENCE.validate_python(stored)
    prompt_version = current_prompt_version()
    out: list[Evidence] = []
    for item in items:
        if (
            not isinstance(item, ClauseEvidence)
            or item.translation_status == TranslationStatus.DONE
        ):
            out.append(item)
            continue
        try:
            version_id, clause_no = parse_evidence_id(item.evidence_id)
        except InvalidEvidenceIdError:
            out.append(item)
            continue
        found = (
            await db.execute(
                select(ClauseTranslation.text, ClauseTranslation.status)
                .join(Clause, Clause.text_hash == ClauseTranslation.text_hash)
                .where(
                    Clause.document_version_id == version_id,
                    Clause.clause_no == clause_no,
                    ClauseTranslation.target_lang == TARGET_LANG,
                    ClauseTranslation.prompt_version == prompt_version,
                )
                .limit(1)
            )
        ).first()
        if found is None:
            out.append(item)
            continue
        done = found.status == TranslationStatus.DONE.value
        out.append(
            item.model_copy(
                update={
                    "translation_ko": found.text if done else None,
                    "translation_status": TranslationStatus(found.status),
                }
            )
        )
    return out


# Pipeline order of the nodes inside a stage, for the step list (03 §2).
_NODE_ORDER = (
    "intake", "index_clauses", "map_model", "prep_actuals", "resolve_rules", "compare",
    "explain", "review_gate", "human_review", "draft", "publish_gate", "publish",
)  # fmt: skip


def has_flag(value: str) -> ColumnElement[bool]:
    return literal(value) == any_(Finding.flags)


# --- runs ---------------------------------------------------------------------------------


async def _projects(db: AsyncSession, runs: list[Run]) -> dict[UUID, Project]:
    ids = {r.project_id for r in runs}
    rows = await db.scalars(select(Project).where(Project.id.in_(ids)))
    return {p.id: p for p in rows}


async def _counts(db: AsyncSession, runs: list[Run]) -> dict[UUID, RunCounts]:
    """Verdicts and flags of the findings in each run's current round (05 §4 `counts`).

    `human_check` and `pending_approval` are flags on findings, so a finding that carries one
    is counted there as well as under its verdict.
    """
    rows = (
        await db.execute(
            select(
                Finding.run_id,
                Finding.verdict,
                func.count(),
                func.count().filter(has_flag(Flag.HUMAN_CHECK.value)),
                func.count().filter(has_flag(Flag.PENDING_APPROVAL.value)),
            )
            .join(
                Run,
                (Run.id == Finding.run_id) & (Run.current_input_set_id == Finding.input_set_id),
            )
            .where(Run.id.in_([r.id for r in runs]))
            .group_by(Finding.run_id, Finding.verdict)
        )
    ).all()
    fields: dict[UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for run_id, verdict, n, human, pending in rows:
        fields[run_id][Verdict(verdict).value] += n
        fields[run_id]["human_check"] += human
        fields[run_id]["pending_approval"] += pending
    excluded = await _compare_summaries(db, runs)
    for run_id, summary in excluded.items():
        fields[run_id]["excluded"] = len(_excluded_items(summary))
    return {r.id: RunCounts(**fields[r.id]) for r in runs}


current_counts = _counts


def period_label(start: dt.date, end: dt.date) -> str:
    """ "2026 Q3", "2026 H1" or the ISO range: the key the dashboard already uses (05 §2.1)."""
    return CheckPeriod(start, end).key


async def review_tallies(db: AsyncSession, runs: list[Run]) -> dict[UUID, ReviewTally]:
    """Open review requests and checklist rows of each run's current round, as stored."""
    ids = [r.id for r in runs]
    requests = dict(
        (
            await db.execute(
                select(ReviewRequest.run_id, func.count())
                .join(
                    Run,
                    (Run.id == ReviewRequest.run_id)
                    & (Run.current_input_set_id == ReviewRequest.input_set_id),
                )
                .where(ReviewRequest.run_id.in_(ids), ReviewRequest.status == REQUEST_PENDING)
                .group_by(ReviewRequest.run_id)
            )
        ).all()
    )
    checklist = {
        run_id: (n, unchecked)
        for run_id, n, unchecked in (
            await db.execute(
                select(
                    ChecklistItem.run_id,
                    func.count(),
                    func.count().filter(ChecklistItem.status == ChecklistStatus.UNCHECKED.value),
                )
                .join(
                    Run,
                    (Run.id == ChecklistItem.run_id)
                    & (Run.current_input_set_id == ChecklistItem.input_set_id),
                )
                .where(ChecklistItem.run_id.in_(ids))
                .group_by(ChecklistItem.run_id)
            )
        ).all()
    }
    return {
        r.id: ReviewTally(
            decisions=requests.get(r.id, 0),
            checklist=checklist.get(r.id, (0, 0))[0],
            checklist_unchecked=checklist.get(r.id, (0, 0))[1],
        )
        for r in runs
    }


async def _compare_summaries(db: AsyncSession, runs: list[Run]) -> dict[UUID, Any]:
    """`compare` step summaries of each run's current round (it stores its excluded items)."""
    rows = await db.execute(
        select(RunStepRow.run_id, RunStepRow.summary)
        .join(
            Run,
            (Run.id == RunStepRow.run_id) & (Run.current_input_set_id == RunStepRow.input_set_id),
        )
        .where(RunStepRow.node == "compare", RunStepRow.run_id.in_([r.id for r in runs]))
    )
    return {run_id: summary for run_id, summary in rows.all()}


def _excluded_items(summary: Any) -> list[ExcludedItem]:
    raw = summary.get("excluded_items") if isinstance(summary, dict) else None
    return [ExcludedItem.model_validate(i) for i in raw] if isinstance(raw, list) else []


async def _updated_at(db: AsyncSession, runs: list[Run]) -> dict[UUID, dt.datetime]:
    # Runs have no updated_at column; the latest step activity is the best signal (04 §2.3).
    touched = {
        run_id: at
        for run_id, at in (
            await db.execute(
                select(
                    RunStepRow.run_id,
                    func.max(func.coalesce(RunStepRow.ended_at, RunStepRow.started_at)),
                )
                .where(RunStepRow.run_id.in_([r.id for r in runs]))
                .group_by(RunStepRow.run_id)
            )
        ).all()
    }
    return {r.id: max(r.created_at, touched.get(r.id) or r.created_at) for r in runs}


async def _revisions(db: AsyncSession, runs: list[Run]) -> dict[UUID, int]:
    """1 for the first run of a project and period, then one more per re-run, by creation."""
    ranked = (
        select(
            Run.id.label("id"),
            func.row_number()
            .over(
                partition_by=(Run.project_id, Run.period_start, Run.period_end),
                order_by=(Run.created_at, Run.id),
            )
            .label("n"),
        )
        .where(Run.project_id.in_({r.project_id for r in runs}))
        .subquery()
    )
    rows = await db.execute(
        select(ranked.c.id, ranked.c.n).where(ranked.c.id.in_([r.id for r in runs]))
    )
    return {run_id: n for run_id, n in rows.all()}


async def _next_test_dates(db: AsyncSession, runs: list[Run]) -> dict[UUID, dt.date]:
    """Earliest `findings.next_test_date` on or after the run's reference date, current round."""
    rows = await db.execute(
        select(Finding.run_id, func.min(Finding.next_test_date))
        .join(Run, (Run.id == Finding.run_id) & (Run.current_input_set_id == Finding.input_set_id))
        .where(
            Run.id.in_([r.id for r in runs if r.status not in {s.value for s in NO_DATES}]),
            Finding.next_test_date >= Run.reference_date,
        )
        .group_by(Finding.run_id)
    )
    return {run_id: day for run_id, day in rows.all() if day is not None}


MAX_RULE_CHAIN = 1000


async def rule_version_numbers(db: AsyncSession, ids: set[UUID]) -> dict[UUID, int]:
    """Version number of a rule: 1 for the first proposal, +1 per `supersedes_id` step back.

    `rule_versions` has no number column; the chain length is the only stored signal (04 §2.4).
    """
    if not ids:
        return {}
    walk = (
        select(
            RuleVersion.id.label("root"),
            RuleVersion.supersedes_id.label("parent"),
            literal(1).label("depth"),
        )
        .where(RuleVersion.id.in_(ids))
        .cte("walk", recursive=True)
    )
    older = aliased(RuleVersion)
    walk = walk.union_all(
        select(walk.c.root, older.supersedes_id, walk.c.depth + 1).where(
            older.id == walk.c.parent,
            # Nothing stops a bad write from looping supersedes_id; cap the walk so a read
            # never hangs on it.
            walk.c.depth < MAX_RULE_CHAIN,
        )
    )
    rows = await db.execute(select(walk.c.root, func.max(walk.c.depth)).group_by(walk.c.root))
    return {root: depth for root, depth in rows.all()}


async def _previous_run_nos(db: AsyncSession, runs: list[Run]) -> dict[UUID, str]:
    parents = {r.parent_run_id for r in runs if r.parent_run_id is not None}
    if not parents:
        return {}
    rows = await db.execute(select(Run.id, Run.run_no).where(Run.id.in_(parents)))
    return {run_id: run_no for run_id, run_no in rows.all()}


async def _rules_labels(db: AsyncSession, runs: list[Run]) -> dict[UUID, str]:
    """ "v{n} ({k})": newest version number and count of approved rules the current round used.

    Language-neutral on purpose; the screen adds the words. A run whose findings pin no
    approved rule has no label (nothing to state).
    """
    approved = exists().where(
        Approval.target_kind == "rule",
        Approval.target_id == Finding.rule_version_id,
        Approval.revoked_reason.is_(None),
    )
    rows = (
        await db.execute(
            select(Finding.run_id, Finding.rule_version_id)
            .join(
                Run,
                (Run.id == Finding.run_id) & (Run.current_input_set_id == Finding.input_set_id),
            )
            .where(
                Run.id.in_([r.id for r in runs]),
                Finding.rule_version_id.is_not(None),
                approved,
            )
            .distinct()
        )
    ).all()
    numbers = await rule_version_numbers(db, {rv for _, rv in rows if rv is not None})
    used: dict[UUID, set[UUID]] = defaultdict(set)
    for run_id, rv in rows:
        if rv is not None:
            used[run_id].add(rv)
    return {
        run_id: f"v{max(numbers[rv] for rv in rvs)} ({len(rvs)})" for run_id, rvs in used.items()
    }


async def run_summaries(db: AsyncSession, runs: list[Run]) -> list[RunSummary]:
    if not runs:
        return []
    projects = await _projects(db, runs)
    counts = await _counts(db, runs)
    updated = await _updated_at(db, runs)
    revisions = await _revisions(db, runs)
    next_dates = await _next_test_dates(db, runs)
    previous = await _previous_run_nos(db, runs)
    labels = await _rules_labels(db, runs)
    tallies = await review_tallies(db, runs)
    return [
        RunSummary(
            id=r.id,
            run_no=r.run_no,
            project=ProjectRef(
                id=str(r.project_id),
                code=projects[r.project_id].code,
                name=projects[r.project_id].name,
            ),
            period=Period(start=r.period_start, end=r.period_end, tz=r.tz),
            reference_date=r.reference_date,
            status=RunStatus(r.status),
            current_node=r.current_node,
            counts=counts[r.id],
            created_at=r.created_at,
            updated_at=updated[r.id],
            # A contract-year calendar ("2030/31 2분기") is stored nowhere yet (02 §1), so the label
            # is the calendar-period key the dashboard already shows.
            period_label=period_label(r.period_start, r.period_end),
            reason=r.reason,
            revision=revisions[r.id],
            next_test_date=next_dates.get(r.id),
            rules_label=labels.get(r.id),
            previous_run_no=previous.get(r.parent_run_id) if r.parent_run_id else None,
            review_tally=tallies[r.id],
        )
        for r in runs
    ]


def _step_summary(raw: Any) -> dict[str, int]:
    """Whole-number entries of a step summary; prep results contribute their work/reuse sums.

    The graph stores `{"prep": {key: {status, work, reuse}}}` and `{"reason": text}`; the
    contract is a flat map of counts (04 §2.3).
    """
    if not isinstance(raw, dict):
        return {}
    out = {k: v for k, v in raw.items() if isinstance(v, int) and not isinstance(v, bool)}
    prep = raw.get("prep")
    if isinstance(prep, dict):
        for field in ("work", "reuse"):
            nested = [
                v[field]
                for v in prep.values()
                if isinstance(v, dict) and isinstance(v.get(field), int)
            ]
            if nested:
                out[field] = out.get(field, 0) + sum(nested)
    return out


async def _steps(db: AsyncSession, run: Run) -> list[RunStep]:
    if run.current_input_set_id is None:
        return []
    rows = (
        await db.scalars(
            select(RunStepRow).where(
                RunStepRow.run_id == run.id, RunStepRow.input_set_id == run.current_input_set_id
            )
        )
    ).all()

    def order(s: RunStepRow) -> tuple[int, int, dt.datetime, UUID]:
        known = _NODE_ORDER.index(s.node) if s.node in _NODE_ORDER else len(_NODE_ORDER)
        return (s.stage, known, s.started_at or s.created_at, s.id)

    return [
        RunStep(
            node=s.node,
            # Display names are the screen's job (labels.ko.json); the node code is the key.
            label=s.node,
            stage=s.stage,
            status=s.status,
            started_at=s.started_at,
            ended_at=s.ended_at,
            summary=_step_summary(s.summary),
        )
        for s in sorted(rows, key=order)
    ]


async def _inputs(db: AsyncSession, run: Run) -> tuple[list[RunInput], list[RunExclusion]]:
    if run.current_input_set_id is None:
        return [], []
    inputs = (
        await db.execute(
            select(
                Document.role,
                Document.title,
                DocumentVersion.version_label,
                DocumentVersion.is_mock,
                RunInputRow.sha256,
            )
            .select_from(RunInputRow)
            .join(DocumentVersion, DocumentVersion.id == RunInputRow.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                RunInputRow.run_id == run.id, RunInputRow.input_set_id == run.current_input_set_id
            )
            .order_by(Document.role, Document.title, DocumentVersion.version_label)
        )
    ).all()
    exclusions = (
        await db.execute(
            select(Document.title, DocumentVersion.version_label, RunInputExclusion.reason)
            .select_from(RunInputExclusion)
            .join(DocumentVersion, DocumentVersion.id == RunInputExclusion.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                RunInputExclusion.run_id == run.id,
                RunInputExclusion.input_set_id == run.current_input_set_id,
            )
            .order_by(Document.title, DocumentVersion.version_label)
        )
    ).all()
    return (
        [
            RunInput(role=role, title=title, version_label=label, is_mock=mock, sha256=sha)
            for role, title, label, mock, sha in inputs
        ],
        [
            RunExclusion(title=title, version_label=label, reason=reason)
            for title, label, reason in exclusions
        ],
    )


async def run_detail(db: AsyncSession, run: Run) -> RunDetail:
    (summary,) = await run_summaries(db, [run])
    inputs, exclusions = await _inputs(db, run)
    return RunDetail(
        **summary.model_dump(),
        input_set_id=run.current_input_set_id,
        steps=await _steps(db, run),
        inputs=inputs,
        exclusions=exclusions,
        missing=list(run.missing),
        # Nothing stores warnings yet; the items left out come from the compare step's summary.
        warnings=[],
        parent_run_id=run.parent_run_id,
        excluded_items=_excluded_items((await _compare_summaries(db, [run])).get(run.id)),
    )


# --- findings -----------------------------------------------------------------------------


def _rule_names(
    config_key: str, metric: str | None, slot_key: str | None
) -> tuple[str | None, list[str]]:
    """(metric display name, rule titles) from the project's reviewed profile (04 §4)."""
    config = load_project(config_key)
    metric_name = next((m.name_ko for m in config.metrics if m.key == metric), None)
    clause_names = {t.key: t.name_ko for t in load_clause_types().types}
    slot = next((s for s in config.slots if s.slot_key == slot_key), None)
    titles = [clause_names[slot.clause_type]] if slot is not None else []
    return metric_name, titles


def finding_rows_from(rows: list[Any]) -> list[FindingRow]:
    """`rows` are (Finding, config_key, metric, slot_key)."""
    out: list[FindingRow] = []
    for f, config_key, metric, slot_key in rows:
        metric_name, titles = _rule_names(config_key, metric, slot_key)
        out.append(
            FindingRow(
                id=f.id,
                run_id=f.run_id,
                input_set_id=f.input_set_id,
                item_key=f.item_key,
                title=metric_name or f.item_key,
                stage=f.stage,
                verdict=f.verdict,
                reason_codes=list(f.reason_codes),
                flags=list(f.flags),
                overridden_by_review=f.overridden_by_review,
                rule_titles=titles,
                next_test_date=f.next_test_date.isoformat() if f.next_test_date else None,
            )
        )
    return out


def finding_select() -> Any:
    return (
        select(Finding, Project.config_key, RuleVersion.metric, RuleVersion.slot_key)
        .join(Run, Run.id == Finding.run_id)
        .join(Project, Project.id == Run.project_id)
        .outerjoin(RuleVersion, RuleVersion.id == Finding.rule_version_id)
    )


def number(value: Any) -> float:
    """A stored calc result is a bare number or `{"value": number}`."""
    if isinstance(value, dict):
        value = value["value"]
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise ValueError(f"calc result is not a number: {type(value).__name__}")
    return float(value)


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _scalar(value: Any) -> bool | float | str | None:
    """Stored calc values are JSON: numbers were saved as decimal strings, dates as ISO strings."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | float | Decimal):
        return float(value)
    if isinstance(value, str) and not _ISO_DATE.fullmatch(value):
        try:
            return float(Decimal(value))
        except InvalidOperation:
            return value
    return str(value)


def _named(values: Any) -> dict[str, bool | float | str | None]:
    if not isinstance(values, dict):
        return {}
    return {str(k): _scalar(v) for k, v in values.items() if not isinstance(v, dict | list)}


def _calc(record: fm.CalcRecord) -> CalcRecord:
    stored = record.intermediates if isinstance(record.intermediates, dict) else {}
    results = record.result.get("results") if isinstance(record.result, dict) else None
    return CalcRecord(
        formula_id=record.formula_id,
        formula_version=record.formula_version,
        inputs=[CalcInput.model_validate(i) for i in record.inputs],
        result=number(record.result),
        input_values=_named(stored.get("inputs")),
        outputs=_named(results),
    )


def pick_own_calc(
    records: list[fm.CalcRecord], used: set[UUID], formula_id: str | None
) -> fm.CalcRecord | None:
    """The record of the item's own formula; without a formula, the first no interpretation uses.

    A COD item has three records (delay, termination, change limit), so "first unused" would
    show the wrong one (I-49).
    """
    unused = [r for r in records if r.id not in used]
    return next((r for r in unused if r.formula_id == formula_id), None) or next(iter(unused), None)


async def finding_detail(db: AsyncSession, row: FindingRow, finding: Finding) -> FindingDetail:
    records = list(
        (
            await db.scalars(
                select(fm.CalcRecord)
                .where(fm.CalcRecord.finding_id == finding.id)
                .order_by(fm.CalcRecord.created_at, fm.CalcRecord.id)
            )
        ).all()
    )
    interpretations = (
        await db.scalars(
            select(fm.InterpretationResult)
            .where(fm.InterpretationResult.finding_id == finding.id)
            .order_by(fm.InterpretationResult.label)
        )
    ).all()
    by_id = {r.id: r for r in records}
    used = {i.calc_record_id for i in interpretations if i.calc_record_id is not None}

    compliance = (
        Compliance.model_validate(finding.compliance) if finding.compliance is not None else None
    )
    if compliance is not None and compliance.calc is None:
        # The compliance calculation is the finding's own record, the one no interpretation uses.
        formula_id = (
            await db.scalar(
                select(RuleVersion.formula_id).where(RuleVersion.id == finding.rule_version_id)
            )
            if finding.rule_version_id is not None
            else None
        )
        own = pick_own_calc(records, used, formula_id)
        if own is not None:
            compliance = compliance.model_copy(update={"calc": _calc(own)})

    return FindingDetail(
        **row.model_dump(),
        consistency=Consistency.model_validate(finding.consistency)
        if finding.consistency is not None
        else None,
        compliance=compliance,
        deviation=Deviation.model_validate(finding.deviation)
        if finding.deviation is not None
        else None,
        evidence=await _evidence(db, finding.evidence),
        explanation=await _explanation(db, finding.id),
        interpretation_results=[
            InterpretationResult(
                label=i.label,
                description=i.description,
                verdict=i.verdict,
                calc=_calc(by_id[i.calc_record_id]) if i.calc_record_id in by_id else None,
            )
            for i in interpretations
        ],
        calcs=[_calc(r) for r in records],
        alert_policy_version=finding.alert_policy_version,
    )


async def _explanation(db: AsyncSession, finding_id: UUID) -> Explanation | None:
    exp = await db.scalar(
        select(fm.Explanation)
        .where(fm.Explanation.finding_id == finding_id)
        .order_by(fm.Explanation.created_at.desc(), fm.Explanation.id.desc())
        .limit(1)
    )
    if exp is None:
        return None
    hypotheses = (
        await db.scalars(
            select(fm.Hypothesis)
            .where(fm.Hypothesis.explanation_id == exp.id)
            .order_by(fm.Hypothesis.created_at, fm.Hypothesis.id)
        )
    ).all()
    questions = (
        await db.scalars(
            select(fm.Question.text)
            .where(fm.Question.explanation_id == exp.id)
            .order_by(fm.Question.created_at, fm.Question.id)
        )
    ).all()
    return Explanation(
        factors=list(exp.factors),
        residual_ratio=float(exp.residual_ratio) if exp.residual_ratio is not None else None,
        unexplained=exp.unexplained,
        hypotheses=[
            Hypothesis(
                text=h.text,
                outcome=h.outcome,
                evidence=await _evidence(db, h.evidence or []),
            )
            for h in hypotheses
        ],
        questions=list(questions),
    )


# --- reports ------------------------------------------------------------------------------


def report_query(project_id: UUID | None, published: bool | None) -> Any:
    """Runs that have a draft, a publication or wait for publishing; the newest decides the row.

    A run in `waiting_publish` is listed as a draft line even before its first draft is saved
    (05 §2.6, wireframe v3 report table).
    """
    draft = (
        select(ReportDraft.run_id, ReportDraft.version, ReportDraft.created_at)
        .ext(distinct_on(ReportDraft.run_id))
        .order_by(ReportDraft.run_id, ReportDraft.version.desc(), ReportDraft.created_at.desc())
        .subquery("d")
    )
    pub = (
        select(
            Publication.run_id,
            Publication.id,
            Publication.version,
            Publication.published_at,
            Publication.published_by,
        )
        .ext(distinct_on(Publication.run_id))
        .order_by(Publication.run_id, Publication.version.desc())
        .subquery("p")
    )
    other_run, other_pub = aliased(Run), aliased(Publication)
    # A newer publication of another run of the same asset and period replaces this report.
    replaced = (
        select(literal(1))
        .select_from(other_run)
        .join(other_pub, other_pub.run_id == other_run.id)
        .where(
            other_run.project_id == Run.project_id,
            other_run.period_start == Run.period_start,
            other_run.period_end == Run.period_end,
            other_run.id != Run.id,
            other_pub.published_at > pub.c.published_at,
        )
        .correlate(Run, pub)
        .exists()
    )
    query = (
        select(
            Run.id,
            Run.run_no,
            Run.project_id,
            Run.reason,
            Run.period_start,
            Run.period_end,
            Run.created_at.label("run_created_at"),
            Project.code.label("project_code"),
            Project.name.label("project_name"),
            draft.c.version.label("draft_version"),
            draft.c.created_at.label("draft_at"),
            pub.c.id.label("pub_id"),
            pub.c.version.label("pub_version"),
            pub.c.published_at,
            pub.c.published_by,
            replaced.label("superseded"),
        )
        .select_from(Run)
        .join(Project, Project.id == Run.project_id)
        .outerjoin(draft, draft.c.run_id == Run.id)
        .outerjoin(pub, pub.c.run_id == Run.id)
        .where(
            (draft.c.run_id.is_not(None))
            | (pub.c.run_id.is_not(None))
            | (Run.status == RunStatus.WAITING_PUBLISH.value)
        )
    )
    if project_id is not None:
        query = query.where(Run.project_id == project_id)
    if published is not None:
        query = query.where(pub.c.id.is_not(None) if published else pub.c.id.is_(None))
    return query, draft, pub


async def publisher_names(db: AsyncSession, rows: list[Any]) -> dict[str, str]:
    """Display names for publications made by a user; `auto` has no person behind it."""
    ids = set()
    for r in rows:
        try:
            ids.add(UUID(r.published_by))
        except (ValueError, TypeError):
            continue  # `auto`, or no publication
    if not ids:
        return {}
    found = await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return {str(uid): name for uid, name in found.all()}


def report_items(rows: list[Any], names: dict[str, str]) -> list[ReportListItem]:
    out = []
    for r in rows:
        published = r.pub_id is not None
        stamps = [t for t in (r.draft_at, r.published_at) if t is not None]
        out.append(
            ReportListItem(
                run_id=r.id,
                run_no=r.run_no,
                project_id=r.project_id,
                version=r.pub_version if published else r.draft_version,
                published=published,
                publication_id=r.pub_id,
                published_at=r.published_at,
                # A run waiting to publish with no draft yet has only its own creation time.
                updated_at=max(stamps) if stamps else r.run_created_at,
                project=ProjectRef(id=str(r.project_id), code=r.project_code, name=r.project_name),
                period_label=period_label(r.period_start, r.period_end),
                period_start=r.period_start,
                period_end=r.period_end,
                reason=r.reason,
                published_by_name=names.get(r.published_by) if published else None,
                superseded=bool(r.superseded) if published else False,
            )
        )
    return out
