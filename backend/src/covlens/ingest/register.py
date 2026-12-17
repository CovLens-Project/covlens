"""Register one uploaded file as a document version and queue its ingest (05 §2.2, D-32).

The API route and `seed-demo` both call `register_version`, so a seeded document is the same
rows and the same `document.ingest` job as one uploaded from the browser. The caller owns the
transaction: nothing here commits.
"""

import datetime as dt
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models.documents import Document, DocumentVersion, Upload
from covlens.db.models.records import AuditEvent
from covlens.db.models.runs import Job, Run, RunInput
from covlens.domain.types import JobKind, RunStatus


class DuplicateVersion(Exception):
    """The document already has a version with the same content hash."""


@dataclass(frozen=True)
class VersionInfo:
    role: str
    folder: str
    title: str
    version_label: str
    valid_from: dt.date | None
    valid_to: dt.date | None
    language: str
    is_mock: bool
    redistributable: bool
    note: str | None


async def invalidate_waiting_review_runs(
    db: AsyncSession, document_id: UUID, version_id: UUID, actor: str
) -> None:
    """A new version of a document a run is waiting on makes that run's review stale (03 §2.3).

    `waiting_supplement` is left alone: a supplement is registered exactly to resume that run.
    The LangGraph checkpoint stays; resume and decisions already refuse a non-waiting run.
    """
    runs = await db.scalars(
        select(Run)
        .where(
            Run.status == RunStatus.WAITING_REVIEW.value,
            Run.id.in_(
                select(RunInput.run_id)
                .join(DocumentVersion, DocumentVersion.id == RunInput.document_version_id)
                .where(
                    DocumentVersion.document_id == document_id,
                    RunInput.input_set_id == Run.current_input_set_id,
                )
            ),
        )
        .with_for_update()
    )
    for run in runs:
        run.status = RunStatus.INVALIDATED.value
        db.add(
            AuditEvent(
                run_id=run.id,
                actor=actor,
                event="run_invalidated",
                target=str(run.id),
                data={"document_id": str(document_id), "document_version_id": str(version_id)},
            )
        )


async def register_version(
    db: AsyncSession,
    *,
    project_id: UUID,
    upload: Upload,
    document: Document | None,
    info: VersionInfo,
    sha256: str,
    size: int,
    uploaded_by: UUID,
) -> DocumentVersion:
    """Create the document (if new), the version, mark the upload used and queue ingest."""
    if document is None:
        document = Document(
            project_id=project_id, role=info.role, folder=info.folder, title=info.title
        )
        db.add(document)
        await db.flush()
    elif await db.scalar(
        select(DocumentVersion.id).where(
            DocumentVersion.document_id == document.id, DocumentVersion.sha256 == sha256
        )
    ):
        raise DuplicateVersion

    version = DocumentVersion(
        document_id=document.id,
        version_label=info.version_label,
        valid_from=info.valid_from,
        valid_to=info.valid_to,
        language=info.language,
        is_mock=info.is_mock,
        redistributable=info.redistributable,
        s3_key=upload.s3_key,
        sha256=sha256,
        size=size,
        mime=upload.mime,
        ingest_status="queued",
        uploaded_by=uploaded_by,
        note=info.note,
    )
    db.add(version)
    await db.flush()
    upload.used = True
    await invalidate_waiting_review_runs(db, document.id, version.id, f"user:{uploaded_by}")
    db.add(
        Job(
            kind=JobKind.DOCUMENT_INGEST.value,
            payload={"document_version_id": str(version.id)},
        )
    )
    return version
