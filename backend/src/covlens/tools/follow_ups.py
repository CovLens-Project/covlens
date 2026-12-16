"""Follow-up rows and the basis frozen with them (D-35, 05 §2.6, screens 51-52).

`publish` creates the rows in the transaction that writes the publication, so this lives below
the graph. The snapshot is a plain JSON dict in the shape `api.follow_up_view.FollowUpSnapshot`
reads; this layer cannot import the API models, and a test keeps the two in step.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import (
    Explanation,
    Finding,
    FollowUp,
    Hypothesis,
    Publication,
)
from covlens.domain.types import FollowUpSource, FollowUpStatus, Verdict


@dataclass(frozen=True)
class NewFollowUp:
    title: str
    source: FollowUpSource = FollowUpSource.MANUAL
    owner: str | None = None
    due_date: dt.date | None = None
    finding_id: uuid.UUID | None = None
    # A hand-written or edited item no longer points at findings (screen 52).
    linked: bool = False


def create_follow_up_rows(
    session: AsyncSession,
    publication: Publication,
    items: list[NewFollowUp],
    snapshot: dict[str, Any],
) -> list[FollowUp]:
    """One open row per item, all sharing the publish-time snapshot. The caller flushes."""
    rows = [
        FollowUp(
            run_id=publication.run_id,
            publication_id=publication.id,
            finding_id=item.finding_id,
            title=item.title,
            owner=item.owner,
            due_date=item.due_date,
            status=FollowUpStatus.OPEN.value,
            source=item.source.value,
            linked=item.linked,
            snapshot=snapshot,
            log=[],
        )
        for item in items
    ]
    session.add_all(rows)
    return rows


async def build_snapshot(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    review_comment: str | None,
) -> dict[str, Any]:
    """Verdicts that need attention, the cause state, hypotheses and their evidence, as stored.

    Nothing is recomputed: every value is read from the rows the report was made from.
    """
    findings = [
        f
        for f in await session.scalars(
            select(Finding)
            .where(Finding.run_id == run_id, Finding.input_set_id == input_set_id)
            .order_by(Finding.stage, Finding.item_key)
        )
        if f.verdict != Verdict.NORMAL.value
    ]
    ids = [f.id for f in findings]
    explanations = (
        list(await session.scalars(select(Explanation).where(Explanation.finding_id.in_(ids))))
        if ids
        else []
    )
    hypotheses = (
        list(
            await session.scalars(
                select(Hypothesis)
                .where(Hypothesis.explanation_id.in_([e.id for e in explanations]))
                .order_by(Hypothesis.created_at, Hypothesis.id)
            )
        )
        if explanations
        else []
    )
    evidence: dict[str, Any] = {}
    for finding in findings:
        for item in finding.evidence or []:
            evidence.setdefault(item["evidence_id"], item)
    cause_status = None
    if explanations:
        cause_status = "unexplained" if any(e.unexplained for e in explanations) else "explained"
    return {
        "findings": [
            {
                "title": f.item_key,
                "verdict": f.verdict,
                "note": ", ".join(f.reason_codes) or None,
            }
            for f in findings
        ],
        "cause_status": cause_status,
        "cause_note": None,
        "hypotheses": [
            {"text": h.text, "outcome": h.outcome, "evidence": list(h.evidence or [])}
            for h in hypotheses
        ],
        "evidence": list(evidence.values()),
        "review_comment": review_comment,
    }
