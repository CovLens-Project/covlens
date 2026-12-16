"""Documents, versions and page images (05 §2.2, §3)."""

import datetime as dt
import hashlib
import logging
from typing import Annotated
from uuid import UUID

import anyio.to_thread
from fastapi import Path, Query
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.errors import ApiError
from covlens.api.routes.projects import PROJECT_NOT_FOUND, Db, Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.routes.uploads import FILE_TOO_LARGE, OperatorUser, Storage
from covlens.api.rules_view import clause_items, clauses_query, count_rows
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.documents import (
    MAX_UPLOAD_BYTES,
    ClauseOut,
    DocumentDetail,
    DocumentOut,
    DocumentRegisterRequest,
    DocumentVersionOut,
    IngestFailure,
    PageImageResponse,
)
from covlens.db.models.accounts import Project
from covlens.db.models.documents import Clause, Document, DocumentVersion, Upload
from covlens.db.models.records import AuditEvent
from covlens.db.models.runs import Job, Run, RunInput
from covlens.domain.types import JobKind, RunStatus
from covlens.storage.s3 import DEFAULT_GET_EXPIRES_S, ObjectNotFound, S3Storage

logger = logging.getLogger(__name__)

router = protected_router

DOCUMENT_NOT_FOUND = "DOCUMENT_NOT_FOUND"
VERSION_NOT_FOUND = "VERSION_NOT_FOUND"
UPLOAD_NOT_FOUND = "UPLOAD_NOT_FOUND"
UPLOAD_ALREADY_USED = "UPLOAD_ALREADY_USED"
UPLOAD_OBJECT_MISSING = "UPLOAD_OBJECT_MISSING"
DUPLICATE_VERSION = "DUPLICATE_VERSION"
ROLE_MISMATCH = "DOCUMENT_ROLE_MISMATCH"
INVALID_VALIDITY = "INVALID_VALIDITY_PERIOD"
PAGE_NOT_REDISTRIBUTABLE = "PAGE_IMAGE_NOT_REDISTRIBUTABLE"
PAGE_NOT_READY = "PAGE_IMAGE_NOT_READY"

HASH_CHUNK_BYTES = 1024 * 1024


def page_image_key(sha256: str, page: int) -> str:
    # A-03's presign_get only signs keys under `pages/`; 04 §3 names `derived/{sha}/pages/`
    # (see report: the two disagree and the page renderer does not exist yet).
    return f"pages/{sha256}/{page}.png"


def _version_out(v: DocumentVersion) -> DocumentVersionOut:
    return DocumentVersionOut(
        id=v.id,
        document_id=v.document_id,
        version_label=v.version_label,
        valid_from=v.valid_from,
        valid_to=v.valid_to,
        language=v.language,
        is_mock=v.is_mock,
        redistributable=v.redistributable,
        sha256=v.sha256,
        size=v.size,
        mime=v.mime,
        ingest_status=v.ingest_status,
        text_extractable=v.text_extractable,
        note=v.note,
        created_at=v.created_at,
    )


def _document_out(doc: Document, latest: DocumentVersion | None) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        project_id=doc.project_id,
        role=doc.role,
        folder=doc.folder or "",
        title=doc.title,
        source_url=doc.source_url,
        is_mock=latest.is_mock if latest is not None else False,
        latest_version=_version_out(latest) if latest is not None else None,
    )


def _versions_newest_first(doc_ids: list[UUID]) -> Select[DocumentVersion]:
    return (
        select(DocumentVersion)
        .where(DocumentVersion.document_id.in_(doc_ids))
        .order_by(DocumentVersion.created_at.desc(), DocumentVersion.id.desc())
    )


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get(
    "/projects/{pid}/documents",
    response_model=ListResponse[DocumentOut],
    tags=["documents"],
    responses={404: ERR},
)
async def list_documents(
    pid: UUID,
    db: Db,
    folder: str | None = None,
    q: str | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[DocumentOut]:
    if await db.scalar(select(Project.id).where(Project.id == pid)) is None:
        raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")
    where = [Document.project_id == pid]
    if folder is not None:
        where.append(Document.folder == folder)
    if q:
        where.append(Document.title.ilike(f"%{_escape_like(q)}%", escape="\\"))
    total = await db.scalar(select(func.count()).select_from(Document).where(*where)) or 0
    docs = (
        await db.scalars(
            select(Document)
            .where(*where)
            .order_by(Document.folder, Document.title, Document.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    latest: dict[UUID, DocumentVersion] = {}
    if docs:
        for v in await db.scalars(_versions_newest_first([d.id for d in docs])):
            latest.setdefault(v.document_id, v)  # first seen is the newest
    return ListResponse[DocumentOut](
        items=[_document_out(d, latest.get(d.id)) for d in docs], total=total
    )


def _hash_object(storage: S3Storage, key: str) -> str:
    digest = hashlib.sha256()
    body = storage.open_stream(key)
    try:
        for chunk in iter(lambda: body.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    finally:
        body.close()
    return digest.hexdigest()


async def _invalidate_waiting_review_runs(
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


@router.post(
    "/projects/{pid}/documents",
    response_model=DocumentVersionOut,
    status_code=201,
    tags=["documents"],
    responses={404: ERR, 409: ERR, 413: ERR, 422: ERR},
)
async def register_document(
    pid: UUID,
    body: DocumentRegisterRequest,
    user: OperatorUser,
    db: Db,
    storage: Storage,
) -> DocumentVersionOut:
    if body.valid_from and body.valid_to and body.valid_from > body.valid_to:
        raise ApiError(422, INVALID_VALIDITY, "valid_from must not be after valid_to")
    if await db.scalar(select(Project.id).where(Project.id == pid)) is None:
        raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")

    # Row lock: two concurrent registrations of one upload cannot both pass the `used` check.
    upload = await db.scalar(
        select(Upload)
        .where(Upload.id == body.upload_id, Upload.project_id == pid)
        .with_for_update()
    )
    if upload is None:
        raise ApiError(404, UPLOAD_NOT_FOUND, "Upload not found for this project")
    if upload.used:
        raise ApiError(409, UPLOAD_ALREADY_USED, "Upload was already registered")

    document: Document | None = None
    if body.document_id is not None:
        document = await db.scalar(
            select(Document).where(Document.id == body.document_id, Document.project_id == pid)
        )
        if document is None:
            raise ApiError(404, DOCUMENT_NOT_FOUND, "Document not found")
        if document.role != body.role.value:
            raise ApiError(
                422,
                ROLE_MISMATCH,
                "A new version keeps the document's role",
                {"document_role": document.role, "requested_role": body.role.value},
            )

    try:
        head = await anyio.to_thread.run_sync(storage.head, upload.s3_key)
    except ObjectNotFound:
        raise ApiError(
            409, UPLOAD_OBJECT_MISSING, "The file was not found in storage; upload it first"
        ) from None
    if head.size > MAX_UPLOAD_BYTES:
        # Signed PUT cannot cap size, so this is the first place the API can see it (I-17).
        await anyio.to_thread.run_sync(storage.delete, upload.s3_key)
        raise ApiError(
            413,
            FILE_TOO_LARGE,
            "File exceeds the upload size limit",
            {"max_bytes": MAX_UPLOAD_BYTES, "size": head.size},
        )
    sha256 = await anyio.to_thread.run_sync(_hash_object, storage, upload.s3_key)

    if document is None:
        document = Document(
            project_id=pid, role=body.role.value, folder=body.folder, title=body.title
        )
        db.add(document)
        await db.flush()
    elif await db.scalar(
        select(DocumentVersion.id).where(
            DocumentVersion.document_id == document.id, DocumentVersion.sha256 == sha256
        )
    ):
        raise ApiError(
            409, DUPLICATE_VERSION, "This document already has a version with the same content"
        )

    version = DocumentVersion(
        document_id=document.id,
        version_label=body.version_label,
        valid_from=body.valid_from,
        valid_to=body.valid_to,
        language=body.language,
        is_mock=body.is_mock,
        redistributable=body.redistributable,
        s3_key=upload.s3_key,
        sha256=sha256,
        size=head.size,
        mime=upload.mime,
        ingest_status="queued",
        uploaded_by=user.id,
        note=body.note,
    )
    db.add(version)
    await db.flush()
    upload.used = True
    await _invalidate_waiting_review_runs(db, document.id, version.id, f"user:{user.id}")
    db.add(
        Job(
            kind=JobKind.DOCUMENT_INGEST.value,
            payload={"document_version_id": str(version.id)},
        )
    )
    await db.commit()
    await db.refresh(version)
    logger.info(
        "document registered",
        extra={"document_id": str(document.id), "version_id": str(version.id), "sha256": sha256},
    )
    return _version_out(version)


@router.get(
    "/documents/{did}",
    response_model=DocumentDetail,
    tags=["documents"],
    responses={404: ERR},
)
async def get_document(did: UUID, db: Db) -> DocumentDetail:
    doc = await db.scalar(select(Document).where(Document.id == did))
    if doc is None:
        raise ApiError(404, DOCUMENT_NOT_FOUND, "Document not found")
    versions = list((await db.scalars(_versions_newest_first([doc.id]))).all())
    failed = [v for v in versions if v.ingest_status == "failed"]
    failures = await _ingest_failures(db, failed)
    base = _document_out(doc, versions[0] if versions else None)
    return DocumentDetail(
        **base.model_dump(),
        versions=[_version_out(v) for v in versions],
        ingest_failures=failures,
    )


async def _ingest_failures(db: AsyncSession, failed: list[DocumentVersion]) -> list[IngestFailure]:
    if not failed:
        return []
    jobs = (
        await db.scalars(
            select(Job)
            .where(
                Job.kind == JobKind.DOCUMENT_INGEST.value,
                Job.payload["document_version_id"].astext.in_([str(v.id) for v in failed]),
            )
            .order_by(Job.created_at.desc(), Job.id.desc())
        )
    ).all()
    newest: dict[str, Job] = {}
    for job in jobs:
        newest.setdefault(job.payload["document_version_id"], job)
    out: list[IngestFailure] = []
    for v in failed:
        found = newest.get(str(v.id))
        # last_error is already masked and truncated by the queue (describe_error).
        out.append(
            IngestFailure(
                version_id=v.id,
                message=(found.last_error if found and found.last_error else "Ingest failed"),
                attempts=found.attempts if found else 0,
            )
        )
    return out


@router.get(
    "/document-versions/{vid}/clauses",
    response_model=ListResponse[ClauseOut],
    tags=["documents"],
    responses={404: ERR},
)
async def list_clauses(
    vid: UUID,
    db: Db,
    q: str | None = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[ClauseOut]:
    if await db.scalar(select(DocumentVersion.id).where(DocumentVersion.id == vid)) is None:
        raise ApiError(404, VERSION_NOT_FOUND, "Document version not found")
    query = clauses_query(vid, q, page)
    total = await count_rows(db, query)
    clauses = (
        await db.scalars(
            query.order_by(
                Clause.page_from.asc().nulls_last(), Clause.created_at, Clause.clause_no, Clause.id
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ListResponse[ClauseOut](items=await clause_items(db, vid, list(clauses)), total=total)


@router.get(
    "/document-versions/{vid}/pages/{n}",
    response_model=PageImageResponse,
    tags=["documents"],
    responses={403: ERR, 404: ERR},
)
async def get_page_image(
    vid: UUID, n: Annotated[int, Path(ge=1)], db: Db, storage: Storage
) -> PageImageResponse:
    version = await db.scalar(select(DocumentVersion).where(DocumentVersion.id == vid))
    if version is None:
        raise ApiError(404, VERSION_NOT_FOUND, "Document version not found")
    if not version.redistributable:
        raise ApiError(
            403, PAGE_NOT_REDISTRIBUTABLE, "Page images are only served for redistributable files"
        )
    key = page_image_key(version.sha256, n)
    try:
        await anyio.to_thread.run_sync(storage.head, key)
    except ObjectNotFound:
        raise ApiError(404, PAGE_NOT_READY, "Page image is not available") from None
    url = storage.presign_get(key, DEFAULT_GET_EXPIRES_S)
    expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=DEFAULT_GET_EXPIRES_S)
    return PageImageResponse(page=n, page_image_url=url, expires_at=expires_at)
