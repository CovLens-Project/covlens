"""Per-version document processing shared by the graph and the `document.ingest` job (03 §4.2).

`index_version` is the whole 2a chain for one document version. A version that already has
clauses is reused, so a second run (or a second caller) does not redo it. Callers own the
transaction: nothing here commits.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Literal

import anyio.to_thread
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause, ClauseLabel, DocumentVersion, Project
from covlens.domain.config import load_clause_types, load_project
from covlens.ingest.clauses import split_clauses, store_clauses
from covlens.ingest.refs import check_reference_consistency, link_references, store_refs
from covlens.ingest.text import ingest_text
from covlens.ingest.translate import translate_document_clauses
from covlens.llm import LlmContext, LlmError, call
from covlens.llm.backend import LlmBackend
from covlens.llm.calllog import CallLog
from covlens.llm.prep import ClauseText as LlmClauseText
from covlens.llm.prep import batches, build_classify_payloads, unknown_clause_ids
from covlens.llm.schemas import ClauseLabels
from covlens.search.chunks import ClauseRef, ClauseText, index_texts, store_clause_chunks
from covlens.search.embedder import Embedder
from covlens.storage.s3 import S3Storage

logger = logging.getLogger(__name__)

CLASSIFY_TASK = "classify_clauses"
TARGET_LANG = "ko"


class MissingDependency(RuntimeError):
    """The caller did not provide something this step needs (a wiring error, not bad data)."""


@dataclass
class PipelineDeps:
    """What per-version processing needs besides the database session."""

    storage: S3Storage | None = None
    embedder: Embedder | None = None
    call_log: CallLog | None = None
    llm_backend: LlmBackend | None = None  # None = the configured default (covlens.llm)

    def need_storage(self) -> S3Storage:
        if self.storage is None:
            raise MissingDependency("storage is not configured")
        return self.storage

    def need_embedder(self) -> Embedder:
        if self.embedder is None:
            raise MissingDependency("embedder is not configured")
        return self.embedder

    def llm_context(self, run_id: uuid.UUID | None, node: str) -> LlmContext:
        # Rule 5: every call is logged, so a missing log is a wiring error.
        if self.call_log is None:
            raise MissingDependency("call_log is not configured")
        return LlmContext(log=self.call_log, run_id=run_id, node=node, backend=self.llm_backend)


class IndexResult(BaseModel):
    outcome: Literal["work", "reuse"]
    clause_count: int
    warnings: list[str] = []  # codes only, never document text


async def _clause_count(session: AsyncSession, version_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(Clause).where(Clause.document_version_id == version_id)
        )
        or 0
    )


async def index_version(
    session: AsyncSession,
    deps: PipelineDeps,
    version: DocumentVersion,
    role: str,
    project: Project,
    *,
    run_id: uuid.UUID | None = None,
    node: str = "index_clauses",
) -> IndexResult:
    existing = await _clause_count(session, version.id)
    if existing:
        return IndexResult(outcome="reuse", clause_count=existing)

    warnings: list[str] = []
    storage = deps.need_storage()
    embedder = deps.need_embedder()

    result = await anyio.to_thread.run_sync(ingest_text, storage, version.s3_key, version.mime)
    extraction = result.extraction
    version.text_extractable = extraction.text_extractable
    if not extraction.text_extractable:
        warnings.append("text_not_extractable")  # "원문 확인 필요" mark (03 §4.2)

    config = load_project(project.config_key)
    drafts = await anyio.to_thread.run_sync(
        split_clauses,
        extraction,
        config.patterns_for(role),
        version.language,
        config.definition_patterns,
    )
    rows = await store_clauses(session, version.id, drafts)

    # Code check only: the LLM `check_xref` step has no caller yet (03 §4.2 (b)).
    refs = check_reference_consistency(link_references(drafts), drafts)
    await store_refs(session, version.id, refs)

    # D-31: title-only parents are indexed with their children's first lines.
    texts = index_texts(
        [
            ClauseRef(clause_id=r.id, clause_no=r.clause_no, heading=r.heading, text=r.text)
            for r in rows
        ]
    )
    await store_clause_chunks(
        session, embedder, [ClauseText(clause_id=i, text=t) for i, t in texts.items()]
    )

    ctx = deps.llm_context(run_id, node) if rows else None
    if ctx is not None:
        if not await _classify(session, ctx, rows):
            warnings.append("classify_failed")
        if version.language != TARGET_LANG:
            # LLM failures are counted inside; they never fail the document (03 §4.2).
            await translate_document_clauses(session, version.id, ctx=ctx)

    version.ingest_status = "done"
    await session.flush()
    logger.info(
        "version indexed",
        extra={"document_version_id": str(version.id), "clauses": len(rows), "warnings": warnings},
    )
    return IndexResult(outcome="work", clause_count=len(rows), warnings=warnings)


async def _classify(session: AsyncSession, ctx: LlmContext, rows: list[Clause]) -> bool:
    """Label clauses 20 at a time. False when any batch failed (labels are then partial)."""
    by_no = {r.clause_no: r for r in rows}
    descriptions = {t.key: t.name_ko for t in load_clause_types().types}
    # clause_no is the ID sent: unique within a version, short, and checked on the way back.
    clauses = [LlmClauseText(clause_id=r.clause_no, text=r.text) for r in rows]
    complete = True
    groups = batches(clauses)
    for group, payload in zip(groups, build_classify_payloads(clauses, descriptions), strict=True):
        try:
            answer = await call(CLASSIFY_TASK, payload, ctx=ctx)
        except LlmError:
            complete = False
            continue
        if not isinstance(answer, ClauseLabels):
            raise TypeError(f"{CLASSIFY_TASK} returned {type(answer).__name__}")
        if unknown_clause_ids(answer, [c.clause_id for c in group]):
            # An answer naming clauses we did not send is not trusted at all.
            complete = False
            continue
        seen: set[str] = set()
        for item in answer.labels:
            if item.clause_id in seen:
                continue
            seen.add(item.clause_id)
            # `confidence` is categorical in the schema but numeric in the column; keeping it
            # NULL is better than inventing a number (rule 1).
            session.add(
                ClauseLabel(clause_id=by_no[item.clause_id].id, label=item.label, source="llm")
            )
    await session.flush()
    return complete
