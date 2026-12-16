"""LLM check of the cross references a rule's basis clauses cite (03 §4.2 (b), §4.5, D-43 (3)).

The code check at ingest (`clause_refs.mismatch`) finds references that disagree with their
peers. This step asks Haiku (`check_xref`) whether the cited clause says what the citing
sentence expects. A reference is asked once per run: the answer is kept by (citing clause,
cited number). The model only answers; a mismatch sends the rule to a person.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause, ClauseRef
from covlens.domain.types import ClauseRefKind
from covlens.graph.cross_references import CrossReferenceFinding, draft_of
from covlens.ingest.refs import find_references
from covlens.llm import LlmContext, LlmError, call
from covlens.llm.prep import BATCH_SIZE, XrefInput, batches, build_xref_payload, unknown_ref_ids
from covlens.llm.schemas import XrefCheck, XrefCheckItem
from covlens.tools.search import InvalidEvidenceIdError, parse_evidence_id

TASK = "check_xref"


@dataclass(frozen=True)
class _Pending:
    key: tuple[uuid.UUID, str]
    clause_no: str
    written: str
    request: XrefInput


@dataclass
class XrefResult:
    mismatches: list[CrossReferenceFinding] = field(default_factory=list)
    failed: bool = False  # a call failed, so some reference was not checked


@dataclass
class XrefChecker:
    """One per `resolve_rules` pass, so a pair of clauses is asked about once per run."""

    _answers: dict[tuple[uuid.UUID, str], XrefCheckItem] = field(default_factory=dict)
    _written: dict[tuple[uuid.UUID, str], tuple[str, str]] = field(default_factory=dict)
    calls: int = 0

    async def check(
        self, session: AsyncSession, ctx: LlmContext, evidence_ids: Sequence[str]
    ) -> XrefResult:
        result = XrefResult()
        pending: list[_Pending] = []
        watched: list[tuple[uuid.UUID, str]] = []
        for evidence_id in dict.fromkeys(evidence_ids):
            pending.extend(await self._pending(session, evidence_id, watched))
        for group in batches(pending, BATCH_SIZE):
            result.failed |= not await self._ask(ctx, group)
        for key in dict.fromkeys(watched):
            answer = self._answers.get(key)
            if answer is not None and not answer.matches:
                clause_no, written = self._written[key]
                result.mismatches.append(
                    CrossReferenceFinding(
                        from_clause_no=clause_no,
                        written_reference=written,
                        suggested_reference=answer.suggested_target or "",
                        check_note=answer.mismatch_reason or None,
                    )
                )
        return result

    async def _pending(
        self, session: AsyncSession, evidence_id: str, watched: list[tuple[uuid.UUID, str]]
    ) -> list[_Pending]:
        try:
            version_id, clause_no = parse_evidence_id(evidence_id)
        except InvalidEvidenceIdError:
            return []
        clause = (
            await session.execute(
                select(Clause).where(
                    Clause.document_version_id == version_id, Clause.clause_no == clause_no
                )
            )
        ).scalar_one_or_none()
        if clause is None:
            return []
        # Broken references have no target to read; the code check reports them. References the
        # code check already flagged go to a person without a model call.
        refs = (
            await session.execute(
                select(ClauseRef, Clause)
                .join(Clause, Clause.id == ClauseRef.to_clause_id)
                .where(
                    ClauseRef.from_clause_id == clause.id,
                    ClauseRef.kind == ClauseRefKind.CROSS_REF.value,
                    ClauseRef.broken.is_(False),
                    ClauseRef.mismatch.is_(False),
                )
                .order_by(ClauseRef.to_clause_no)
            )
        ).all()
        raw_refs = {r.to_clause_no: r for r in find_references(draft_of(clause))}
        out: list[_Pending] = []
        for ref, target in refs:
            key = (clause.id, ref.to_clause_no)
            raw = raw_refs.get(ref.to_clause_no)
            written = raw.raw if raw else ref.to_clause_no
            self._written.setdefault(key, (clause.clause_no, written))
            watched.append(key)
            if key in self._answers or any(p.key == key for p in out):
                continue
            out.append(
                _Pending(
                    key,
                    clause.clause_no,
                    written,
                    XrefInput(
                        ref_id=str(ref.id),
                        ref_label=written,
                        citing_text=raw.sentence if raw else clause.text,
                        target_clause_id=f"clause:{target.document_version_id}:{target.clause_no}",
                        target_text=target.text,
                    ),
                )
            )
        return out

    async def _ask(self, ctx: LlmContext, group: list[_Pending]) -> bool:
        payload = build_xref_payload([p.request for p in group])
        self.calls += 1
        try:
            out = await call(TASK, payload, ctx=ctx)
        except LlmError:
            return False
        if not isinstance(out, XrefCheck):
            raise TypeError(f"{TASK} returned {type(out).__name__}")
        by_ref = {p.request.ref_id: p for p in group}
        # An id the model made up is dropped; a reference it left out stays unchecked.
        unknown = set(unknown_ref_ids(out, by_ref))
        for item in out.checks:
            if item.ref_id not in unknown:
                self._answers[by_ref[item.ref_id].key] = item
        return all(p.key in self._answers for p in group)
