"""Cross-reference findings of rule basis clauses (03 §4.2, §4.5). Moved out of the node so
the slot logic can use it without importing the node module."""

import re
from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause, ClauseRef
from covlens.ingest.clauses import ClauseDraft
from covlens.ingest.refs import (
    ResolvedRef,
    check_reference_consistency,
    find_references,
    link_references,
)
from covlens.tools.search import InvalidEvidenceIdError, parse_evidence_id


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


def draft_of(clause: Clause) -> ClauseDraft:
    return ClauseDraft(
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
        draft = draft_of(clause)
        findings.extend(
            _finding(draft, ref.to_clause_no, ref.suggested_target or "", ref.check_note)
            for ref in refs
        )
    return findings


_TRAILING_ITEM = re.compile(r"\([^()]+\)$")


def parent_clause_no(clause_no: str) -> str | None:
    """`7.1(a)` -> `7.1`. A number without a trailing `(x)` has no parent here: "7" or "7.1"
    would widen the range to whole chapters (D-56, I-46)."""
    match = _TRAILING_ITEM.search(clause_no)
    if match is None or match.start() == 0:
        return None
    return clause_no[: match.start()]


def sibling_clause_nos(clause_no: str, all_clause_nos: Iterable[str]) -> list[str]:
    """Clauses of the same document version under the same parent, the clause itself included.
    Deeper items (`7.1(a)(i)`) are not siblings of `7.1(a)`."""
    parent = parent_clause_no(clause_no)
    if parent is None:
        return []
    return sorted(
        no
        for no in set(all_clause_nos)
        if parent_clause_no(no) == parent and no.startswith(parent + "(")
    )


class SiblingCrossReference(BaseModel):
    """A clause next to a basis clause whose stored reference check found a mismatch."""

    model_config = ConfigDict(frozen=True)

    clause_no: str
    evidence_ids: list[str]  # the clause in each document version where it was found
    findings: list[CrossReferenceFinding]


async def load_sibling_cross_references(
    session: AsyncSession, evidence_ids: Sequence[str]
) -> list[SiblingCrossReference]:
    """Stored mismatches of the siblings of the basis clauses (D-56 (2)). Only the clauses
    under the same parent are read, never the whole document."""
    found: dict[str, SiblingCrossReference] = {}
    seen: set[str] = set()
    for evidence_id in evidence_ids:
        try:
            version_id, clause_no = parse_evidence_id(evidence_id)
        except InvalidEvidenceIdError:
            continue
        if parent_clause_no(clause_no) is None:
            continue
        numbers = (
            await session.scalars(
                select(Clause.clause_no).where(Clause.document_version_id == version_id)
            )
        ).all()
        siblings = [f"clause:{version_id}:{no}" for no in sibling_clause_nos(clause_no, numbers)]
        new = [e for e in siblings if e not in seen]
        seen.update(new)
        if not new:
            continue
        for sibling_id in new:
            findings = await load_cross_reference_findings(session, [sibling_id])
            if not findings:
                continue
            no = parse_evidence_id(sibling_id)[1]
            earlier = found.get(no)
            found[no] = SiblingCrossReference(
                clause_no=no,
                evidence_ids=[*(earlier.evidence_ids if earlier else []), sibling_id],
                findings=[*(earlier.findings if earlier else []), *findings],
            )
    return [found[no] for no in sorted(found)]
