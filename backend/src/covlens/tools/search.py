"""`search_clauses(query, project_id, filters, k)` and `get_clause(...)` (03 §5, B-05).

Arguments are validated by Pydantic models because in hypothesis checking (03 §4.7) the
model chooses them. Failures are raised, never turned into empty results.
"""

import datetime as dt
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause, Document, DocumentVersion
from covlens.ingest.clauses import clause_evidence_id
from covlens.search.embedder import Embedder
from covlens.search.hybrid import ClauseFilter, ClauseHit, SearchMode, hybrid_search

MAX_K = 50
_EVIDENCE_PREFIX = "clause:"


class ClauseNotFoundError(LookupError):
    pass


class InvalidEvidenceIdError(ValueError):
    pass


class SearchClausesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str = Field(min_length=1, max_length=2000)
    filters: ClauseFilter
    k: int = Field(default=8, ge=1, le=MAX_K)
    mode: SearchMode = "hybrid"


class GetClauseArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1, max_length=500)


class GetClauseByNoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_version_id: uuid.UUID
    clause_no: str = Field(min_length=1, max_length=100)


class ClauseDetail(BaseModel):
    model_config = ConfigDict(frozen=True)

    clause_id: uuid.UUID
    evidence_id: str
    document_version_id: uuid.UUID
    document_title: str
    document_role: str
    version_label: str
    valid_from: dt.date | None
    valid_to: dt.date | None
    is_mock: bool
    clause_no: str
    heading: str | None
    text: str
    language: str
    page_from: int | None
    page_to: int | None
    bbox: list[float] | None
    needs_source_check: bool


async def search_clauses(
    session: AsyncSession,
    embedder: Embedder,
    query: str,
    filters: ClauseFilter,
    k: int = 8,
    *,
    mode: SearchMode = "hybrid",
) -> list[ClauseHit]:
    args = SearchClausesArgs(query=query, filters=filters, k=k, mode=mode)
    return await hybrid_search(
        session, embedder, args.query, args.filters, k=args.k, mode=args.mode
    )


def parse_evidence_id(evidence_id: str) -> tuple[uuid.UUID, str]:
    """Split `clause:{doc_version}:{clause_no}`; the clause number may itself hold colons."""
    args = GetClauseArgs(evidence_id=evidence_id)
    if not args.evidence_id.startswith(_EVIDENCE_PREFIX):
        raise InvalidEvidenceIdError("not a clause evidence id")
    _, _, rest = args.evidence_id.partition(_EVIDENCE_PREFIX)
    version, sep, clause_no = rest.partition(":")
    try:
        version_id = uuid.UUID(version)
    except ValueError as exc:
        raise InvalidEvidenceIdError("evidence id has no valid document version") from exc
    if not sep or not clause_no:
        raise InvalidEvidenceIdError("evidence id has no clause number")
    return version_id, clause_no


async def get_clause(session: AsyncSession, evidence_id: str) -> ClauseDetail:
    version_id, clause_no = parse_evidence_id(evidence_id)
    return await get_clause_by_no(session, version_id, clause_no)


async def get_clause_by_no(
    session: AsyncSession, document_version_id: uuid.UUID, clause_no: str
) -> ClauseDetail:
    args = GetClauseByNoArgs(document_version_id=document_version_id, clause_no=clause_no)
    row = (
        await session.execute(
            select(Clause, DocumentVersion, Document)
            .join(DocumentVersion, DocumentVersion.id == Clause.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Clause.document_version_id == args.document_version_id,
                Clause.clause_no == args.clause_no,
            )
        )
    ).first()
    if row is None:
        raise ClauseNotFoundError(
            f"clause {args.clause_no} not found in {args.document_version_id}"
        )
    clause, version, document = row
    bbox: Any = clause.bbox
    return ClauseDetail(
        clause_id=clause.id,
        evidence_id=clause_evidence_id(clause.document_version_id, clause.clause_no),
        document_version_id=clause.document_version_id,
        document_title=document.title,
        document_role=document.role,
        version_label=version.version_label,
        valid_from=version.valid_from,
        valid_to=version.valid_to,
        is_mock=version.is_mock,
        clause_no=clause.clause_no,
        heading=clause.heading,
        text=clause.text,
        language=clause.language,
        page_from=clause.page_from,
        page_to=clause.page_to,
        bbox=[float(x) for x in bbox] if bbox else None,
        needs_source_check=clause.needs_source_check,
    )
