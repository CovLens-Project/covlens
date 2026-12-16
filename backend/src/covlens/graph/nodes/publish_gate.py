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
from covlens.graph.draft_core import issues_of, latest_draft, load_basis
from covlens.graph.state import ResumePayload, RunState

ACTOR = "system:publish_gate"


class DraftNotPublishable(Exception):
    """The stored draft has problems that only a person can fix."""


async def current_draft(session: AsyncSession, state: RunState) -> ReportDraft:
    """The newest version of the draft the run points at.

    A person's edit through the API is a new version (F-05), so the id kept in the state is
    only where to look: the gate and `publish` act on the newest version of that round.
    """
    first = await session.get(ReportDraft, uuid.UUID(state["draft_id"] or ""))
    if first is None:
        raise LookupError(f"draft {state['draft_id']} not found")
    newest = await latest_draft(session, first.run_id, first.input_set_id)
    return newest or first


async def draft_issues(session: AsyncSession, state: RunState) -> list[DraftIssueOut]:
    """Problems of the newest draft, recomputed from its stored sentences."""
    draft = await current_draft(session, state)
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


async def _already_blocked(state: RunState) -> bool:
    """True when this node already stopped this draft once, so this execution is a resume.

    The node body runs again from the top on resume; the stop is recorded before the first
    interrupt, so the audit row is the only thing that survives to tell the two apart.
    """
    async with get_sessions()() as session:
        rows = await session.scalars(
            select(AuditEvent).where(
                AuditEvent.run_id == uuid.UUID(state["run_id"]),
                AuditEvent.event == "auto_publish_blocked",
            )
        )
        return any((row.data or {}).get("draft_id") == state["draft_id"] for row in rows)


async def _consumed(state: RunState) -> set[str]:
    async with get_sessions()() as session:
        rows = await session.scalars(
            select(AuditEvent.target).where(
                AuditEvent.run_id == uuid.UUID(state["run_id"]),
                AuditEvent.event == "publish_resume_consumed",
            )
        )
        return {t for t in rows if t is not None}


async def _mark_consumed(state: RunState, key: str) -> None:
    async with get_sessions()() as session, session.begin():
        session.add(
            AuditEvent(
                run_id=uuid.UUID(state["run_id"]), actor=ACTOR,
                event="publish_resume_consumed", target=key,
                data={"draft_id": state["draft_id"]},
            )
        )  # fmt: skip


async def run(state: RunState) -> dict[str, Any]:
    review = state.get("review")
    # review_gate found nothing to review: auto publish, if the draft is clean. A stop that
    # already happened must consume its resume value, or a draft a person fixed would look clean
    # here and be recorded as "auto" (05 §2.6).
    if review is None and not await _already_blocked(state):
        issues = await _issues(state)
        if not issues:
            return {}
        await _note_once(state, "auto_publish_blocked", issues)
    # LangGraph replays every earlier resume value to the same interrupt call when the node runs
    # again, so the first replayed value would win. Only a value not seen before is decided on:
    # the consumed count is kept in the audit log, the one thing that outlives a node re-run.
    consumed = await _consumed(state)
    turn = 0
    while True:
        value = interrupt({"draft_id": state.get("draft_id")})
        key = f"{state.get('draft_id')}:{turn}"
        turn += 1
        if key in consumed:
            continue
        await _mark_consumed(state, key)
        payload = ResumePayload.model_validate(value)
        if payload.route != "publish":
            raise ValueError("publish_gate resumes only with route 'publish'")
        issues = await _issues(state)
        if not issues:
            # `publish` reads who published; the review stage may have had another person.
            kept = {**(review or {}), "published_by": str(payload.reviewer_id)}
            if payload.publish_request is not None:
                kept["publish_request"] = payload.publish_request.model_dump(mode="json")
            return {"review": kept}
        await _note_once(state, "publish_blocked", issues)
