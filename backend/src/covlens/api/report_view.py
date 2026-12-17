"""A report draft and a publication as the API shows them (05 §2.6, D-42).

The draft is stored in the graph's shape (paragraphs of sentences with evidence ids, see
`domain/draft_checks`) and shown as sections of sentences with evidence objects. Evidence is
looked up in the findings' stored evidence and in the calc records the findings rest on, with
one query per table however long the draft is. An id that matches nothing is left out here;
the validation already marks it as `unknown_evidence`.
"""

import json
from typing import Any
from uuid import UUID

import anyio
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.run_view import finding_rows_from, finding_select, period_label, publisher_names
from covlens.api.run_view import number as _number
from covlens.api.schemas.common import CalcEvidence, Evidence, ProjectRef
from covlens.api.schemas.reports import (
    Publication as PublicationOut,
)
from covlens.api.schemas.reports import (
    PublicationMarket,
    ReportSection,
    ReportSentence,
    ReportValidation,
    ValidationIssue,
    WatchlistProposal,
)
from covlens.api.schemas.reports import (
    ReportDraft as ReportDraftOut,
)
from covlens.db.models import findings as fm
from covlens.db.models.accounts import Project
from covlens.db.models.findings import Finding
from covlens.db.models.review import Publication, ReportDraft
from covlens.db.models.review import WatchlistProposal as WatchlistProposalRow
from covlens.db.models.runs import Run
from covlens.domain.draft_checks import DraftIssueOut, DraftSections, DraftValidation
from covlens.storage.s3 import ObjectNotFound, S3Storage

_EVIDENCE = TypeAdapter(list[Evidence])
CALC_PREFIX = "calc:"


def section_key(item_key: str | None, paragraph: int) -> str:
    """A finding's paragraph is keyed by the finding; a person's own by its position."""
    return item_key if item_key is not None else f"p{paragraph}"


async def _evidence_lookup(
    db: AsyncSession, run_id: UUID, input_set_id: UUID, wanted: set[str]
) -> dict[str, Evidence]:
    found: dict[str, Evidence] = {}
    if not wanted:
        return found
    findings = list(
        await db.scalars(
            select(Finding).where(Finding.run_id == run_id, Finding.input_set_id == input_set_id)
        )
    )
    for finding in findings:
        for item in _EVIDENCE.validate_python(finding.evidence or []):
            found.setdefault(item.evidence_id, item)
    calc_ids: list[UUID] = []
    for evidence_id in wanted:
        if evidence_id.startswith(CALC_PREFIX):
            try:
                calc_ids.append(UUID(evidence_id[len(CALC_PREFIX) :]))
            except ValueError:
                continue  # not an id of ours: left out, and the validation marks it
    if calc_ids:
        for record in await db.scalars(
            select(fm.CalcRecord).where(
                fm.CalcRecord.id.in_(calc_ids),
                fm.CalcRecord.finding_id.in_([f.id for f in findings]),
            )
        ):
            found[f"{CALC_PREFIX}{record.id}"] = CalcEvidence(
                kind="calc",
                evidence_id=f"{CALC_PREFIX}{record.id}",
                formula_id=record.formula_id,
                result=_number(record.result),
            )
    return found


async def _titles(db: AsyncSession, run_id: UUID, input_set_id: UUID) -> dict[str, str]:
    rows = (
        await db.execute(
            finding_select().where(Finding.run_id == run_id, Finding.input_set_id == input_set_id)
        )
    ).all()
    return {r.item_key: r.title for r in finding_rows_from(list(rows))}


async def draft_sections(db: AsyncSession, draft: ReportDraft) -> list[ReportSection]:
    stored = DraftSections.model_validate(draft.sections)
    wanted = {e for p in stored.paragraphs for s in p.sentences for e in s.evidence_ids}
    lookup = await _evidence_lookup(db, draft.run_id, draft.input_set_id, wanted)
    titles = await _titles(db, draft.run_id, draft.input_set_id)
    out: list[ReportSection] = []
    for n, paragraph in enumerate(stored.paragraphs):
        key = section_key(paragraph.item_key, n)
        out.append(
            ReportSection(
                key=key,
                title=titles.get(paragraph.item_key or "", key),
                sentences=[
                    ReportSentence(
                        text=s.sentence,
                        evidence=[lookup[e] for e in s.evidence_ids if e in lookup],
                    )
                    for s in paragraph.sentences
                ],
            )
        )
    return out


def api_issues(stored: DraftSections, issues: list[DraftIssueOut]) -> list[ValidationIssue]:
    return [
        ValidationIssue(
            section_key=section_key(stored.paragraphs[i.paragraph].item_key, i.paragraph),
            sentence_index=i.sentence,
            code=i.code,
            message=i.message,
            detail=i.detail,
        )
        for i in issues
    ]


def api_validation(stored: DraftSections, validation: DraftValidation) -> ReportValidation:
    return ReportValidation(passed=validation.passed, issues=api_issues(stored, validation.issues))


async def watchlist_proposals(db: AsyncSession, run_id: UUID) -> list[WatchlistProposal]:
    """The run's stored proposals; the draft step writes them, so they exist before publishing."""
    rows = (
        await db.scalars(
            select(WatchlistProposalRow)
            .where(WatchlistProposalRow.run_id == run_id)
            .order_by(WatchlistProposalRow.created_at, WatchlistProposalRow.id)
        )
    ).all()
    if not rows:
        return []
    found = (
        await db.execute(finding_select().where(Finding.id.in_([w.finding_id for w in rows])))
    ).all()
    named = {r.id: r for r in finding_rows_from(list(found))}
    return [
        WatchlistProposal(
            finding_id=w.finding_id,
            reason=w.reason,
            recheck_date=w.recheck_date.isoformat() if w.recheck_date else None,
            title=named[w.finding_id].title if w.finding_id in named else None,
            verdict=named[w.finding_id].verdict if w.finding_id in named else None,
            item_key=named[w.finding_id].item_key if w.finding_id in named else None,
        )
        for w in rows
    ]


async def draft_view(db: AsyncSession, draft: ReportDraft) -> ReportDraftOut:
    """The stored validation is shown as it is; only the gate and the edit recompute it."""
    stored = DraftSections.model_validate(draft.sections)
    validation = DraftValidation.model_validate(draft.validation or {"passed": True, "issues": []})
    return ReportDraftOut(
        run_id=draft.run_id,
        input_set_id=draft.input_set_id,
        version=draft.version,
        sections=await draft_sections(db, draft),
        validation=api_validation(stored, validation),
        edited_by=draft.edited_by,
        watchlist=await watchlist_proposals(db, draft.run_id),
    )


async def read_bundle(storage: S3Storage, key: str) -> dict[str, Any]:
    """The stored bundle, or {} when the object is gone; the row keeps no copy of its fields."""
    try:
        raw = await anyio.to_thread.run_sync(storage.read_bytes, key)
    except ObjectNotFound:
        return {}
    body: Any = json.loads(raw)
    return body if isinstance(body, dict) else {}


def bundle_review_comment(bundle: dict[str, Any]) -> str | None:
    comment = bundle.get("review_comment")
    return comment if isinstance(comment, str) else None


def bundle_market(bundle: dict[str, Any]) -> list[PublicationMarket] | None:
    """None for a bundle written before `market` existed (D-08)."""
    items = bundle.get("market")
    if not isinstance(items, list):
        return None
    return [PublicationMarket.model_validate(i) for i in items]


# --- publications -------------------------------------------------------------------------


async def publication_detail(
    db: AsyncSession,
    pub: Publication,
    review_comment: str | None = None,
    market: list[PublicationMarket] | None = None,
) -> PublicationOut | None:
    run = await db.scalar(select(Run).where(Run.id == pub.run_id))
    project = await db.scalar(select(Project).where(Project.id == run.project_id)) if run else None
    if run is None or project is None:
        return None
    draft = await db.scalar(select(ReportDraft).where(ReportDraft.id == pub.report_draft_id))
    previous = await db.execute(
        select(Publication.id, Publication.version)
        .where(Publication.run_id == run.id, Publication.version < pub.version)
        .order_by(Publication.version.desc())
        .limit(1)
    )
    prev = previous.first()
    names = await publisher_names(db, [pub])
    iset = draft.input_set_id if draft is not None else run.current_input_set_id
    rows = (
        await db.execute(
            finding_select()
            .where(Finding.run_id == run.id, Finding.input_set_id == iset)
            .order_by(Finding.stage, Finding.item_key)
        )
    ).all()
    watch = await watchlist_proposals(db, run.id)
    # Questions of the newest explanation of each finding in the published round.
    latest_explanation = (
        select(fm.Explanation.id)
        .join(Finding, Finding.id == fm.Explanation.finding_id)
        .where(Finding.run_id == run.id, Finding.input_set_id == iset)
        .ext(distinct_on(fm.Explanation.finding_id))
        .order_by(
            fm.Explanation.finding_id, fm.Explanation.created_at.desc(), fm.Explanation.id.desc()
        )
    )
    questions = (
        await db.scalars(
            select(fm.Question.text)
            .where(fm.Question.explanation_id.in_(latest_explanation))
            .order_by(fm.Question.created_at, fm.Question.id)
        )
    ).all()
    return PublicationOut(
        id=pub.id,
        run_id=run.id,
        version=pub.version,
        published_by=pub.published_by,
        published_at=pub.published_at,
        verdict_table=[r.model_dump(mode="json") for r in finding_rows_from(list(rows))],
        cause_report=await draft_sections(db, draft) if draft is not None else [],
        watchlist=watch,
        questionnaire=list(questions),
        project=ProjectRef(id=str(project.id), code=project.code, name=project.name),
        run_no=run.run_no,
        period_label=period_label(run.period_start, run.period_end),
        period_start=run.period_start,
        period_end=run.period_end,
        reference_date=run.reference_date,
        published_by_name=names.get(pub.published_by),
        previous_publication_id=prev[0] if prev else None,
        previous_version=prev[1] if prev else None,
        review_comment=review_comment,
        market=market,
    )
