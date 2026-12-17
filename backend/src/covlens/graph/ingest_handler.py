"""Queue handler for `document.ingest` (02 §3, 03 §4.2).

Payload: `{"document_version_id": "<uuid>"}`. Indexing at registration does the same work
`index_clauses` would do inside a run, so the run later finds the version already indexed
(`reuse`). Other formats (xlsx model, actuals CSV, JSON) are parsed by `map_model` and
`prep_actuals` in the run, so here they only become `done`.
"""

import uuid
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import Document, DocumentVersion, Project
from covlens.db.models.documents import Clause
from covlens.domain.types import IngestStatus, JobKind
from covlens.graph.handlers import JobHandler
from covlens.graph.prep_inputs import is_text_source
from covlens.ingest.pipeline import PipelineDeps, index_version
from covlens.ingest.translate import translate_document_clauses

NODE = "document.ingest"
TRANSLATE_NODE = "clause.translate"


async def _set_status(
    sessions: async_sessionmaker[AsyncSession], version_id: uuid.UUID, status: IngestStatus
) -> None:
    async with sessions() as session, session.begin():
        await session.execute(
            update(DocumentVersion)
            .where(DocumentVersion.id == version_id)
            .values(ingest_status=status.value)
        )


async def _ingest(
    sessions: async_sessionmaker[AsyncSession], deps: PipelineDeps, version_id: uuid.UUID
) -> None:
    # One transaction: a failure leaves no half-written clauses behind for the retry.
    async with sessions() as session, session.begin():
        version = await session.get(DocumentVersion, version_id)
        if version is None:
            raise LookupError(f"document version {version_id} not found")
        document = await session.get(Document, version.document_id)
        if document is None:
            raise LookupError(f"document {version.document_id} not found")
        if not is_text_source(document.role, version.mime):
            version.ingest_status = IngestStatus.DONE.value
            return
        project = await session.get(Project, document.project_id)
        if project is None:
            raise LookupError(f"project {document.project_id} not found")
        await index_version(session, deps, version, document.role, project, node=NODE)
        # `index_version` only writes `done` when it indexes; a reused version (a second job,
        # or one `index_clauses` already did) must not stay `running`.
        version.ingest_status = IngestStatus.DONE.value


def make_ingest_handlers(
    sessions: async_sessionmaker[AsyncSession], deps: PipelineDeps, *, max_attempts: int
) -> dict[JobKind, JobHandler]:
    async def ingest(job: Any) -> None:
        version_id = uuid.UUID(str(job.payload["document_version_id"]))
        # `running` while attempts remain; the queue requeues on the exception below.
        await _set_status(sessions, version_id, IngestStatus.RUNNING)
        try:
            await _ingest(sessions, deps, version_id)
        except Exception:
            if job.attempts >= max_attempts:
                # Last attempt: the queue marks the job failed, we mark the version (02 §3).
                await _set_status(sessions, version_id, IngestStatus.FAILED)
            raise

    async def translate(job: Any) -> None:
        # A person asked for this one clause again; LLM failures are recorded on the
        # translation row (03 §4.2), anything else raises and the queue retries.
        clause_id = uuid.UUID(str(job.payload["clause_id"]))
        async with sessions() as session, session.begin():
            clause = await session.get(Clause, clause_id)
            if clause is None:
                raise LookupError(f"clause {clause_id} not found")
            await translate_document_clauses(
                session,
                clause.document_version_id,
                ctx=deps.llm_context(None, TRANSLATE_NODE),
                only_clause_id=clause_id,
            )

    return {JobKind.DOCUMENT_INGEST: ingest, JobKind.CLAUSE_TRANSLATE: translate}
