"""Publish confirmation stop (interrupt 2, 03 §2.4, §4.8).

No review (auto publish) passes straight through, unless the stored draft still has a problem:
then a person is needed after all. After a resume the stored draft (a person may have edited
it) is checked again; the API refuses a publish with open problems (05 §2.6), so this is the
guard for a call that got past it.
"""

import datetime as dt
import hashlib
import uuid
from typing import Any

from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import AuditEvent, ReportDraft
from covlens.domain.draft_checks import DraftIssueOut, DraftSections
from covlens.graph.deps import get_sessions
from covlens.graph.draft_core import issues_of, load_basis
from covlens.graph.state import ResumePayload, RunState

ACTOR = "system:publish_gate"


class DraftNotPublishable(Exception):
    """The stored draft has problems that only a person can fix."""


async def draft_issues(session: AsyncSession, state: RunState) -> list[DraftIssueOut]:
    """Problems of the draft the run points at, recomputed from its stored sentences."""
    draft = await session.get(ReportDraft, uuid.UUID(state["draft_id"] or ""))
    if draft is None:
        raise LookupError(f"draft {state['draft_id']} not found")
    basis = await load_basis(
        session,
        run_id=draft.run_id,
        input_set_id=draft.input_set_id,
        reference_date=dt.date.fromisoformat(state["reference_date"]),
        period=(
            dt.date.fromisoformat(state["period"]["start"]),
            dt.date.fromisoformat(state["period"]["end"]),
        ),
    )
    return issues_of(DraftSections.model_validate(draft.sections), basis)


async def _note_once(state: RunState, event: str, issues: list[DraftIssueOut]) -> None:
    """One audit row per distinct problem list: a resume runs this node body again."""
    digest = hashlib.sha256(
        "|".join(f"{i.code}:{i.paragraph}:{i.sentence}:{i.detail}" for i in issues).encode()
    ).hexdigest()[:16]
    run_id = uuid.UUID(state["run_id"])
    async with get_sessions()() as session, session.begin():
        seen = await session.scalar(
            select(AuditEvent.id).where(
                AuditEvent.run_id == run_id, AuditEvent.event == event, AuditEvent.target == digest
            )
        )
        if seen is None:
            session.add(
                AuditEvent(
                    run_id=run_id, actor=ACTOR, event=event, target=digest,
                    data={"draft_id": state["draft_id"], "issues": len(issues),
                          "codes": sorted({i.code for i in issues})},
                )
            )  # fmt: skip


async def _issues(state: RunState) -> list[DraftIssueOut]:
    async with get_sessions()() as session:
        return await draft_issues(session, state)


async def run(state: RunState) -> dict[str, Any]:
    review = state.get("review")
    if review is None:
        # review_gate found nothing to review: auto publish, if the draft is clean.
        issues = await _issues(state)
        if not issues:
            return {}
        await _note_once(state, "auto_publish_blocked", issues)
    while True:
        value = interrupt({"draft_id": state.get("draft_id")})
        payload = ResumePayload.model_validate(value)
        if payload.route != "publish":
            raise ValueError("publish_gate resumes only with route 'publish'")
        issues = await _issues(state)
        if not issues:
            # `publish` reads who published; the review stage may have had another person.
            return {"review": {**(review or {}), "published_by": str(payload.reviewer_id)}}
        await _note_once(state, "publish_blocked", issues)
