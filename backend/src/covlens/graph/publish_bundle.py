"""The published bundle (03 §4.8): judgment table, cause report, Watchlist proposals, question
drafts and an audit summary, as one JSON object stored in S3 under a version key.

Every number comes from DB rows (findings, calc records); the only model text is the draft's
sentences, already checked. Nothing here says where the input material came from (D-32).
"""

import datetime as dt
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import (
    AuditEvent,
    CalcRecord,
    Explanation,
    Finding,
    Hypothesis,
    LlmCall,
    MarketSnapshot,
    Project,
    Question,
    ReportDraft,
    ReviewDecision,
    RuleVersion,
    Run,
    WatchlistProposal,
)

BUNDLE_FORMAT = "covlens.publication.v1"


class CalcOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    formula_id: str
    formula_version: str
    result: Any


class JudgmentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_key: str
    verdict: str
    reason_codes: list[str]
    flags: list[str]
    consistency: Any
    compliance: Any
    deviation: Any
    evidence: Any
    rule: dict[str, Any] | None
    calcs: list[CalcOut]
    overridden_by_review: bool


class ExplanationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_key: str
    factors: Any
    residual_ratio: str | None
    unexplained: bool
    hypotheses: list[dict[str, Any]]


class WatchlistOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_key: str
    reason: str
    recheck_date: dt.date | None


class QuestionOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_key: str
    to_role: str
    text: str
    reason: str


class AuditSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_set_id: uuid.UUID
    rule_version_ids: list[uuid.UUID]
    calc_count: int
    llm_calls: dict[str, int]
    decisions: list[dict[str, Any]]
    event_count: int


class MarketOut(BaseModel):
    """One stored market summary as the screen shows it; reference context only (SR-16)."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    indicator: str
    period_start: dt.datetime
    period_end: dt.datetime
    summary: dict[str, Any]
    attribution: str


class Bundle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: str = BUNDLE_FORMAT
    run_id: uuid.UUID
    run_no: str
    project_code: str
    period_start: dt.date
    period_end: dt.date
    reference_date: dt.date
    version: int
    report_draft_id: uuid.UUID
    published_by: str
    published_at: dt.datetime
    judgment_table: list[JudgmentRow]
    cause_report: dict[str, Any]
    watchlist: list[WatchlistOut]
    questions: list[QuestionOut]
    audit_summary: AuditSummary
    # The publisher's note (D-42); None for an auto publish or when none was written.
    review_comment: str | None = None
    # Market indicators the reviewer saw next to the table (D-45); empty when none were stored.
    # Never a judgment input, so nothing above is derived from it.
    market: list[MarketOut] = []


def bundle_key(run_id: uuid.UUID, version: int) -> str:
    return f"publications/{run_id}/v{version}.json"


async def build_bundle(
    session: AsyncSession,
    *,
    run: Run,
    draft: ReportDraft,
    version: int,
    published_by: str,
    published_at: dt.datetime,
    review_comment: str | None = None,
) -> Bundle:
    project = await session.get(Project, run.project_id)
    if project is None:
        raise LookupError(f"project {run.project_id} not found")
    findings = list(
        await session.scalars(
            select(Finding)
            .where(Finding.run_id == run.id, Finding.input_set_id == draft.input_set_id)
            .order_by(Finding.item_key)
        )
    )
    ids = [f.id for f in findings]
    key_of = {f.id: f.item_key for f in findings}
    rule_ids = sorted({f.rule_version_id for f in findings if f.rule_version_id is not None})
    rules = {
        r.id: r
        for r in (
            await session.scalars(select(RuleVersion).where(RuleVersion.id.in_(rule_ids)))
            if rule_ids
            else []
        )
    }
    calcs: dict[uuid.UUID, list[CalcRecord]] = {i: [] for i in ids}
    if ids:
        for record in await session.scalars(
            select(CalcRecord)
            .where(CalcRecord.finding_id.in_(ids))
            .order_by(CalcRecord.created_at, CalcRecord.id)
        ):
            calcs[record.finding_id].append(record)

    table = [
        JudgmentRow(
            item_key=f.item_key,
            verdict=f.verdict,
            reason_codes=list(f.reason_codes),
            flags=list(f.flags),
            consistency=f.consistency,
            compliance=f.compliance,
            deviation=f.deviation,
            evidence=f.evidence,
            rule=_rule_summary(rules.get(f.rule_version_id)) if f.rule_version_id else None,
            calcs=[
                CalcOut(
                    evidence_id=f"calc:{c.id}",
                    formula_id=c.formula_id,
                    formula_version=c.formula_version,
                    result=c.result,
                )
                for c in calcs[f.id]
            ],
            overridden_by_review=f.overridden_by_review,
        )
        for f in findings
    ]

    explanations: list[ExplanationOut] = []
    questions: list[QuestionOut] = []
    if ids:
        for e in await session.scalars(
            select(Explanation).where(Explanation.finding_id.in_(ids)).order_by(Explanation.id)
        ):
            hyps = list(
                await session.scalars(
                    select(Hypothesis)
                    .where(Hypothesis.explanation_id == e.id)
                    .order_by(Hypothesis.created_at, Hypothesis.id)
                )
            )
            explanations.append(
                ExplanationOut(
                    item_key=key_of[e.finding_id],
                    factors=e.factors,
                    residual_ratio=None if e.residual_ratio is None else str(e.residual_ratio),
                    unexplained=e.unexplained,
                    hypotheses=[
                        {"text": h.text, "outcome": h.outcome, "evidence": h.evidence} for h in hyps
                    ],
                )
            )
            questions += [
                QuestionOut(
                    item_key=key_of[e.finding_id], to_role=q.to_role, text=q.text, reason=q.reason
                )
                for q in await session.scalars(
                    select(Question)
                    .where(Question.explanation_id == e.id)
                    .order_by(Question.created_at, Question.id)
                )
            ]
    watchlist = [
        WatchlistOut(item_key=key_of[w.finding_id], reason=w.reason, recheck_date=w.recheck_date)
        for w in await session.scalars(
            select(WatchlistProposal)
            .where(WatchlistProposal.run_id == run.id)
            .order_by(WatchlistProposal.created_at, WatchlistProposal.id)
        )
        if w.finding_id in key_of
    ]

    calls = await session.execute(
        select(LlmCall.task, func.count()).where(LlmCall.run_id == run.id).group_by(LlmCall.task)
    )
    decisions = [
        {"action": d.action, "reviewer_id": str(d.reviewer_id), "reason": d.reason,
         "at": d.created_at.isoformat()}
        for d in await session.scalars(
            select(ReviewDecision)
            .where(ReviewDecision.run_id == run.id)
            .order_by(ReviewDecision.created_at, ReviewDecision.id)
        )
    ]  # fmt: skip
    event_count = await session.scalar(
        select(func.count()).select_from(AuditEvent).where(AuditEvent.run_id == run.id)
    )
    # Rows belong to the run, not an input set: the table has no input_set_id column.
    market = [
        MarketOut(
            provider=m.provider,
            indicator=m.indicator,
            period_start=m.period_start,
            period_end=m.period_end,
            summary=m.summary,
            attribution=m.attribution,
        )
        for m in await session.scalars(
            select(MarketSnapshot)
            .where(MarketSnapshot.run_id == run.id)
            .order_by(
                MarketSnapshot.provider, MarketSnapshot.indicator, MarketSnapshot.period_start
            )
        )
    ]
    return Bundle(
        run_id=run.id,
        run_no=run.run_no,
        project_code=project.code,
        period_start=run.period_start,
        period_end=run.period_end,
        reference_date=run.reference_date,
        version=version,
        report_draft_id=draft.id,
        published_by=published_by,
        published_at=published_at,
        review_comment=review_comment,
        market=market,
        judgment_table=table,
        cause_report={
            "paragraphs": draft.sections.get("paragraphs", []),
            "explanations": explanations,
        },
        watchlist=watchlist,
        questions=questions,
        audit_summary=AuditSummary(
            input_set_id=draft.input_set_id,
            rule_version_ids=rule_ids,
            calc_count=sum(len(v) for v in calcs.values()),
            llm_calls={task: int(n) for task, n in calls},
            decisions=decisions,
            event_count=int(event_count or 0),
        ),
    )


def _rule_summary(rule: RuleVersion | None) -> dict[str, Any] | None:
    if rule is None:
        return None
    return {
        "id": str(rule.id),
        "slot_key": rule.slot_key,
        "metric": rule.metric,
        "comparator": rule.comparator,
        "threshold": rule.threshold,
        "formula_id": rule.formula_id,
        "status": rule.status,
    }
