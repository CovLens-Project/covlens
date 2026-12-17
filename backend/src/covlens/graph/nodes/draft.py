"""Node `draft` (03 §4.8): report paragraphs from verdict, cause and decision rows only.

One model call per finding, checked by code; what is wrong goes back once as feedback, and
what is still wrong is stored as a marked problem for the person at `publish_gate`. Numbers in
the draft are never replaced here (rule 1): a mismatch is marked, not fixed.

Re-entry (03 §1): a draft a person edited is never overwritten; an unedited one is reused
while its basis is the same and replaced by a new version when the findings changed.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import AuditEvent, ReportDraft, WatchlistProposal
from covlens.domain.draft_checks import (
    DraftParagraphOut,
    DraftSections,
    DraftSentenceOut,
    to_validation,
)
from covlens.domain.types import Verdict
from covlens.graph.deps import NodeDeps, get_deps, get_sessions
from covlens.graph.draft_core import (
    DraftBasis,
    ItemBasis,
    feedback_lines,
    issues_of,
    latest_draft,
    load_basis,
)
from covlens.graph.state import RunState
from covlens.llm import LlmError, call
from covlens.llm.explain import build_draft_payload
from covlens.llm.schemas import DraftParagraphs

NODE = "draft"
ACTOR = "system:draft"
# One regeneration with the problems as feedback, then a person decides (03 §4.8).
MAX_REGENERATIONS = 1
# An answer cut at max_tokens would be cut again if sent unchanged, so it is asked again once,
# shorter (I-48 P6). With the regeneration this caps the calls of one finding.
MAX_TRUNCATION_RETRIES = 1
MAX_CALLS_PER_ITEM = 1 + MAX_REGENERATIONS + MAX_TRUNCATION_RETRIES
TRUNCATION_FEEDBACK = (
    "the previous answer was cut off: write one paragraph of at most 6 short sentences"
)


def _paragraphs(item_key: str, answer: DraftParagraphs) -> list[DraftParagraphOut]:
    """One section per finding: the code names the sections, the model only fills them (I-48 P8).

    The model may write several paragraphs for the finding; they become one section, in order,
    so a key never appears twice in the draft.
    """
    sentences = [
        DraftSentenceOut(sentence=s.sentence, evidence_ids=list(s.evidence_ids))
        for paragraph in answer.paragraphs
        for s in paragraph
    ]
    return [DraftParagraphOut(item_key=item_key, sentences=sentences)]


async def _generate(
    deps: NodeDeps,
    run_id: uuid.UUID,
    item_key: str,
    item: ItemBasis,
    basis: DraftBasis,
    warnings: list[dict[str, Any]],
) -> tuple[list[DraftParagraphOut], int]:
    """Paragraphs of one finding and how many regenerations it took."""
    ctx = deps.llm_context(run_id, NODE)
    ctx.evidence_ids = sorted(r.evidence_id for r in item.refs)
    feedback: list[str] = []
    paragraphs: list[DraftParagraphOut] = []
    regenerations = 0
    truncations = 0
    calls = 0
    while calls < MAX_CALLS_PER_ITEM:
        calls += 1
        payload = build_draft_payload(
            item.summary, item.hypotheses, item.refs, item.decisions, prior_feedback=feedback
        )
        try:
            answer = await call("draft_paragraphs", payload, ctx=ctx)
            if not isinstance(answer, DraftParagraphs):
                raise TypeError("draft_paragraphs answer has the wrong type")
        except LlmError as exc:
            if getattr(exc, "outcome", "") == "max_tokens" and truncations < MAX_TRUNCATION_RETRIES:
                truncations += 1
                feedback = [TRUNCATION_FEEDBACK]
                continue
            warnings.append(
                {
                    "source": NODE,
                    "code": "llm_failed",
                    "item_key": item_key,
                    "message": "draft unavailable",
                    "error": type(exc).__name__,
                }
            )
            # The first answer, if any, stands; with none the paragraph is marked empty.
            return paragraphs or [DraftParagraphOut(item_key=item_key, sentences=[])], regenerations
        paragraphs = _paragraphs(item_key, answer)
        issues = issues_of(DraftSections(basis_hash="", paragraphs=paragraphs), basis)
        if not issues or regenerations == MAX_REGENERATIONS:
            break
        feedback = feedback_lines(issues)
        regenerations += 1
    return paragraphs, regenerations


def _needs_watching(verdict: str) -> bool:
    return verdict in (
        Verdict.CAUTION.value,
        Verdict.SUSPECTED_BREACH.value,
        Verdict.UNDETERMINABLE.value,
    )


async def _store(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    basis: DraftBasis,
    paragraphs: list[DraftParagraphOut],
    regenerations: int,
) -> ReportDraft:
    sections = DraftSections(basis_hash=basis.fingerprint(), paragraphs=paragraphs)
    validation = to_validation(issues_of(sections, basis))
    newest = await session.scalar(
        select(func.max(ReportDraft.version)).where(ReportDraft.run_id == run_id)
    )
    draft = ReportDraft(
        run_id=run_id,
        input_set_id=input_set_id,
        version=(newest or 0) + 1,
        sections=sections.model_dump(mode="json"),
        validation=validation.model_dump(mode="json"),
    )
    session.add(draft)
    await session.flush()
    # Watchlist proposals are code, not model output: verdict and the recheck date the
    # finding already carries. Rewritten with each new draft so a re-entry adds no rows.
    await session.execute(delete(WatchlistProposal).where(WatchlistProposal.run_id == run_id))
    for item in basis.items.values():
        if _needs_watching(item.verdict):
            codes = ", ".join(item.reason_codes)
            session.add(
                WatchlistProposal(
                    run_id=run_id,
                    finding_id=item.finding_id,
                    reason=f"{item.verdict}: {codes}" if codes else item.verdict,
                    recheck_date=item.next_test_date,
                )
            )
    session.add(
        AuditEvent(
            run_id=run_id,
            actor=ACTOR,
            event="draft_created",
            target=str(draft.id),
            data={
                "version": draft.version,
                "issues": len(validation.issues),
                "regenerations": regenerations,
            },
        )
    )
    return draft


async def run(state: RunState) -> dict[str, Any]:
    sessions = get_sessions()
    deps = get_deps()
    run_id = uuid.UUID(state["run_id"])
    input_set_id = uuid.UUID(state["input_set_id"])
    period = (
        dt.date.fromisoformat(state["period"]["start"]),
        dt.date.fromisoformat(state["period"]["end"]),
    )
    warnings: list[dict[str, Any]] = []
    async with sessions() as session, session.begin():
        basis = await load_basis(
            session,
            run_id=run_id,
            input_set_id=input_set_id,
            reference_date=dt.date.fromisoformat(state["reference_date"]),
            period=period,
        )
        existing = await latest_draft(session, run_id, input_set_id)
        if existing is not None:
            same = existing.sections.get("basis_hash") == basis.fingerprint()
            if existing.edited_by is not None:
                if not same:
                    warnings.append(
                        {
                            "source": NODE,
                            "code": "edited_draft_stale",
                            "message": "findings changed after the draft was edited",
                        }
                    )
                return {"draft_id": str(existing.id), "warnings": warnings}
            if same:
                return {"draft_id": str(existing.id)}

    # The model is called with no transaction open: a slow call must not hold a connection.
    paragraphs: list[DraftParagraphOut] = []
    regenerations = 0
    for key, item in basis.items.items():
        if not item.refs:
            # Nothing citable: the finding stays in the judgment table only.
            continue
        found, count = await _generate(deps, run_id, key, item, basis, warnings)
        paragraphs += found
        regenerations += count

    async with sessions() as session, session.begin():
        draft = await _store(
            session,
            run_id=run_id,
            input_set_id=input_set_id,
            basis=basis,
            paragraphs=paragraphs,
            regenerations=regenerations,
        )
        issue_count = len((draft.validation or {}).get("issues", []))
        draft_id = str(draft.id)
    return {
        "draft_id": draft_id,
        "warnings": warnings,
        "step_summary": {"paragraphs": len(paragraphs), "issues": issue_count,
                         "regenerations": regenerations},
    }  # fmt: skip
