"""Node `resolve_rules` (03 §4.5). Part 1 of D-04: the cross-reference check only.

The node body (`run`) is still the skeleton and changes nothing; slot resolution lands with
the rest of D-04.
"""

import re
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause, ClauseRef
from covlens.graph.state import RunState
from covlens.ingest.clauses import ClauseDraft
from covlens.ingest.refs import (
    ResolvedRef,
    check_reference_consistency,
    find_references,
    link_references,
)
from covlens.tools.search import parse_evidence_id


class CrossReferenceFinding(BaseModel):
    """A basis clause cites a clause that its peers do not cite for the same subject."""

    model_config = ConfigDict(frozen=True)

    from_clause_no: str
    written_reference: str  # as written, e.g. "cláusula 10.1(k)"
    suggested_reference: str  # the same wording with the suggested number
    needs_human: bool = True  # the code never decides which reference is right (03 §4.2)
    check_note: str | None = None


def _written_form(clause: ClauseDraft, to_clause_no: str) -> str:
    for raw_ref in find_references(clause):
        if raw_ref.to_clause_no == to_clause_no:
            return raw_ref.raw
    return to_clause_no


def _finding(
    clause: ClauseDraft, to_clause_no: str, suggested: str, note: str | None
) -> CrossReferenceFinding:
    written = _written_form(clause, to_clause_no)
    # Keep the reader's wording ("cláusula ...") and swap only the number.
    suggested_text = (
        re.sub(re.escape(to_clause_no), suggested, written, count=1)
        if to_clause_no in written
        else suggested
    )
    return CrossReferenceFinding(
        from_clause_no=clause.clause_no,
        written_reference=written,
        suggested_reference=suggested_text,
        check_note=note,
    )


def find_cross_reference_findings(
    clauses: Sequence[ClauseDraft], *, clause: str
) -> list[CrossReferenceFinding]:
    """Pure version: link and check the references of one document, report those of `clause`."""
    by_no = {c.clause_no: c for c in clauses}
    if clause not in by_no:
        raise LookupError(f"clause {clause!r} is not in the document")
    refs: list[ResolvedRef] = check_reference_consistency(link_references(clauses), clauses)
    return [
        _finding(by_no[clause], ref.to_clause_no, ref.suggested_target, ref.check_note)
        for ref in refs
        if ref.from_clause_no == clause and ref.mismatch and ref.suggested_target
    ]


async def load_cross_reference_findings(
    session: AsyncSession, evidence_ids: Sequence[str]
) -> list[CrossReferenceFinding]:
    """DB version for the node: stored `clause_refs.mismatch` of the rule's basis clauses."""
    findings: list[CrossReferenceFinding] = []
    for evidence_id in evidence_ids:
        version_id, clause_no = parse_evidence_id(evidence_id)
        clause = (
            await session.execute(
                select(Clause).where(
                    Clause.document_version_id == version_id, Clause.clause_no == clause_no
                )
            )
        ).scalar_one_or_none()
        if clause is None:
            continue
        refs = (
            (
                await session.execute(
                    select(ClauseRef).where(
                        ClauseRef.from_clause_id == clause.id,
                        ClauseRef.mismatch.is_(True),
                        ClauseRef.suggested_target.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        draft = ClauseDraft(
            clause_no=clause.clause_no,
            display_no="",
            heading=clause.heading,
            text=clause.text,
            text_hash=clause.text_hash,
            language=clause.language,
            page_from=clause.page_from,
            page_to=clause.page_to,
            bbox=None,
            needs_source_check=clause.needs_source_check,
        )
        findings.extend(
            _finding(draft, ref.to_clause_no, ref.suggested_target or "", ref.check_note)
            for ref in refs
        )
    return findings


async def run(state: RunState) -> dict[str, Any]:
    return {}
