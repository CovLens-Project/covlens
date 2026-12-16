"""Index step: manifest files -> documents, versions, clauses, chunks in the evaluation DB.

No LLM is used here (10 §4). A file whose hash is already indexed with the same embedder and
pipeline version is not processed again, so reruns are fast. A changed file replaces the
older rows of the same document, otherwise old and new text would both be searchable.
"""

import datetime as dt
import logging
import uuid
from collections.abc import Callable
from pathlib import Path

import anyio.to_thread
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import Clause, Document, DocumentVersion, Project
from covlens.domain.config import load_project
from covlens.ingest.clauses import split_clauses, store_clauses
from covlens.ingest.text import extract_text, mime_from_key, sha256_hex
from covlens.search.chunks import ClauseRef, ClauseText, index_texts, store_clause_chunks
from covlens.search.embedder import BgeM3OnnxEmbedder, Embedder, FakeEmbedder
from eval.manifest import Manifest, SourceEntry

logger = logging.getLogger("eval.indexing")

# Bump when splitting or chunking changes so cached rows are rebuilt.
PIPELINE_VERSION = "4"
NOTE_PREFIX = "eval-index"


class IndexedVersion(BaseModel):
    code: str
    project: str  # vl | at
    project_id: uuid.UUID
    role: str
    language: str
    label: str
    valid_from: dt.date | None
    valid_to: dt.date | None
    is_mock: bool
    version_id: uuid.UUID
    clause_count: int
    reused: bool

    def valid_on(self, day: dt.date) -> bool:
        """Same rule as the search filter: valid_from <= day < valid_to, NULL open-ended."""
        return (self.valid_from is None or self.valid_from <= day) and (
            self.valid_to is None or day < self.valid_to
        )


class IndexReport(BaseModel):
    versions: list[IndexedVersion]
    missing_files: list[str]  # code@version, file not on disk
    empty: list[str]  # code@version, no clause found (split rules or scanned PDF)


def embedder_id(embedder: Embedder, model_dir: str | None = None) -> str:
    """Name and version of the embedder, recorded with every result (10 §4)."""
    if isinstance(embedder, FakeEmbedder):
        return f"fake-hash-{embedder.dim}"
    if isinstance(embedder, BgeM3OnnxEmbedder) and model_dir:
        files = sorted(Path(model_dir).glob("*.onnx"))
        if files:
            return f"bge-m3-onnx:{files[0].name}:{files[0].stat().st_size}"
    return type(embedder).__name__


def _tag(emb_id: str) -> str:
    return f"{NOTE_PREFIX}:{PIPELINE_VERSION}:{emb_id}"


async def _project_id(session: AsyncSession, code: str) -> uuid.UUID:
    upper = code.upper()
    found = await session.scalar(select(Project.id).where(Project.code == upper))
    if found is not None:
        return found
    cfg = load_project(code)
    row = Project(code=upper, name=f"EVAL {upper}", language="en", config_key=cfg.code)
    session.add(row)
    await session.flush()
    return row.id


async def _document_id(
    session: AsyncSession, project_id: uuid.UUID, code: str, role: str
) -> uuid.UUID:
    found = await session.scalar(
        select(Document.id).where(Document.project_id == project_id, Document.title == code)
    )
    if found is not None:
        return found
    doc = Document(project_id=project_id, role=role, title=code)
    session.add(doc)
    await session.flush()
    return doc.id


async def _purge_other_versions(
    session: AsyncSession, document_id: uuid.UUID, keep_label: str, keep_id: uuid.UUID
) -> None:
    """Rows of the same label with another hash are the stale copy of an edited file."""
    stale = list(
        await session.scalars(
            select(DocumentVersion.id).where(
                DocumentVersion.document_id == document_id,
                DocumentVersion.version_label == keep_label,
                DocumentVersion.id != keep_id,
            )
        )
    )
    if stale:
        await session.execute(delete(Clause).where(Clause.document_version_id.in_(stale)))
        await session.execute(delete(DocumentVersion).where(DocumentVersion.id.in_(stale)))


async def _index_one(
    sessions: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    emb_id: str,
    code: str,
    entry: SourceEntry,
    data: bytes,
) -> tuple[IndexedVersion, bool]:
    digest = sha256_hex(data)
    tag = _tag(emb_id)
    async with sessions() as session:
        project_id = await _project_id(session, entry.project)
        document_id = await _document_id(session, project_id, code, entry.role.value)
        version = await session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document_id, DocumentVersion.sha256 == digest
            )
        )
        reused = False
        if version is not None and version.note == tag:
            count = await session.scalar(
                select(func.count())
                .select_from(Clause)
                .where(Clause.document_version_id == version.id)
            )
            reused = bool(count)
        if version is None:
            version = DocumentVersion(
                document_id=document_id,
                version_label=entry.version,
                language=entry.language,
                s3_key=f"eval/{entry.path}",
                sha256=digest,
                size=len(data),
                mime=mime_from_key(entry.path),
                ingest_status="done",
            )
            session.add(version)
        # Metadata may be edited in the manifest without touching the file.
        version.version_label = entry.version
        version.valid_from = entry.valid_from
        version.valid_to = entry.valid_to
        version.language = entry.language
        version.is_mock = entry.is_mock
        version.redistributable = entry.redistributable
        await session.flush()
        if not reused:
            extraction = await anyio.to_thread.run_sync(extract_text, data, version.mime)
            version.text_extractable = extraction.text_extractable
            project = load_project(entry.project)
            drafts = split_clauses(
                extraction,
                project.patterns_for(entry.role),
                entry.language,
                project.definition_patterns,
            )
            rows = await store_clauses(session, version.id, drafts)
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
            version.note = tag
            count = len(rows)
        await _purge_other_versions(session, document_id, entry.version, version.id)
        await session.commit()
        indexed = IndexedVersion(
            code=code,
            project=entry.project,
            project_id=project_id,
            role=entry.role.value,
            language=entry.language,
            label=entry.version,
            valid_from=entry.valid_from,
            valid_to=entry.valid_to,
            is_mock=entry.is_mock,
            version_id=version.id,
            clause_count=int(count or 0),
            reused=reused,
        )
    return indexed, reused


async def index_sources(
    sessions: async_sessionmaker[AsyncSession],
    manifest: Manifest,
    sources_dir: Path,
    embedder: Embedder,
    emb_id: str,
    *,
    progress: Callable[[str], None] = lambda _msg: None,
) -> IndexReport:
    versions: list[IndexedVersion] = []
    missing: list[str] = []
    empty: list[str] = []
    for code, entries in manifest.sources.items():
        for entry in entries:
            path = sources_dir / entry.path
            if not path.is_file():
                missing.append(f"{code}@{entry.version}")
                continue
            indexed, reused = await _index_one(
                sessions, embedder, emb_id, code, entry, path.read_bytes()
            )
            progress(
                f"{code}@{entry.version}: {indexed.clause_count} clauses"
                + (" (cached)" if reused else "")
            )
            if indexed.clause_count == 0:
                empty.append(f"{code}@{entry.version}")
            versions.append(indexed)
    return IndexReport(versions=versions, missing_files=missing, empty=empty)
