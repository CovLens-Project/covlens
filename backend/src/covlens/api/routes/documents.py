"""Documents, versions and page images (05 §2.2, §3)."""

import datetime as dt
import hashlib
import logging
from typing import Annotated
from uuid import UUID

import anyio.to_thread
from fastapi import Path, Query
from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.errors import ApiError
from covlens.api.routes.projects import PROJECT_NOT_FOUND, Db, Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.routes.uploads import FILE_TOO_LARGE, OperatorUser, Storage
from covlens.api.rules_view import clause_items, clauses_query, count_rows
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.documents import (
    MAX_UPLOAD_BYTES,
    ClauseDiffCounts,
    ClauseDiffItem,
    ClauseOut,
    DocumentDetail,
    DocumentOut,
    DocumentRegisterRequest,
    DocumentUpdate,
    DocumentVersionOut,
    DocumentVersionUpdate,
    IngestFailure,
    PageImageResponse,
    TranslationRequestOut,
    VersionCompareResponse,
)
from covlens.db.models.accounts import Project
from covlens.db.models.documents import (
    ActualSeries,
    CellMapping,
    Clause,
    ClauseTranslation,
    Document,
    DocumentVersion,
    ModelCell,
    OutageEvent,
    Upload,
)
from covlens.db.models.records import AuditEvent
from covlens.db.models.runs import Job, Run, RunInput, RunInputExclusion
from covlens.domain.types import IngestStatus, JobKind, RunStatus
from covlens.ingest.translate import TARGET_LANG, current_prompt_version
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
CLAUSE_NOT_FOUND = "CLAUSE_NOT_FOUND"
TRANSLATION_NOT_RETRYABLE = "TRANSLATION_NOT_RETRYABLE"
TRANSLATION_ALREADY_QUEUED = "TRANSLATION_ALREADY_QUEUED"
VERSION_NOT_IN_DOCUMENT = "VERSION_NOT_IN_DOCUMENT"
VERSION_PINNED = "VERSION_PINNED"
VERSION_IN_USE = "VERSION_IN_USE"
VERSION_INGESTING = "VERSION_INGESTING"
INGEST_NOT_FAILED = "INGEST_NOT_FAILED"
FIELD_NOT_NULLABLE = "FIELD_NOT_NULLABLE"

EXCERPT_CHARS = 160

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


def _excerpt(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= EXCERPT_CHARS else flat[:EXCERPT_CHARS].rstrip() + "..."


@router.patch(
    "/documents/{did}",
    response_model=DocumentOut,
    tags=["documents"],
    responses={403: ERR, 404: ERR, 422: ERR},
)
async def update_document(
    did: UUID, body: DocumentUpdate, user: OperatorUser, db: Db
) -> DocumentOut:
    doc = await db.scalar(select(Document).where(Document.id == did).with_for_update())
    if doc is None:
        raise ApiError(404, DOCUMENT_NOT_FOUND, "Document not found")
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes and changes["title"] is None:
        raise ApiError(422, FIELD_NOT_NULLABLE, "title cannot be cleared", {"field": "title"})
    if changes.get("folder", "") is None:
        changes["folder"] = ""
    for field, value in changes.items():
        setattr(doc, field, value)
    if changes:
        db.add(
            AuditEvent(
                actor=f"user:{user.id}",
                event="document.updated",
                target=str(doc.id),
                data={"fields": sorted(changes)},
            )
        )
    await db.commit()
    latest = await db.scalar(_versions_newest_first([doc.id]).limit(1))
    return _document_out(doc, latest)


@router.get(
    "/documents/{did}/compare",
    response_model=VersionCompareResponse,
    tags=["documents"],
    responses={404: ERR, 422: ERR},
)
async def compare_versions(
    did: UUID,
    db: Db,
    from_version: Annotated[UUID, Query(alias="from")],
    to_version: Annotated[UUID, Query(alias="to")],
) -> VersionCompareResponse:
    if await db.scalar(select(Document.id).where(Document.id == did)) is None:
        raise ApiError(404, DOCUMENT_NOT_FOUND, "Document not found")
    owned = set(
        (
            await db.scalars(
                select(DocumentVersion.id).where(
                    DocumentVersion.document_id == did,
                    DocumentVersion.id.in_([from_version, to_version]),
                )
            )
        ).all()
    )
    missing = [v for v in (from_version, to_version) if v not in owned]
    if missing:
        raise ApiError(
            422,
            VERSION_NOT_IN_DOCUMENT,
            "Both versions must belong to this document",
            {"version_ids": [str(v) for v in missing]},
        )

    async def clauses_of(version_id: UUID) -> dict[str, Clause]:
        rows = await db.scalars(
            select(Clause)
            .where(Clause.document_version_id == version_id)
            .order_by(Clause.page_from.nulls_last(), Clause.created_at, Clause.clause_no)
        )
        return {c.clause_no: c for c in rows}

    old, new = await clauses_of(from_version), await clauses_of(to_version)
    added = [ClauseDiffItem(clause_no=n, heading=c.heading, excerpt=_excerpt(c.text))
             for n, c in new.items() if n not in old]  # fmt: skip
    removed = [ClauseDiffItem(clause_no=n, heading=c.heading, excerpt=_excerpt(c.text))
               for n, c in old.items() if n not in new]  # fmt: skip
    changed = [
        ClauseDiffItem(
            clause_no=n,
            heading=c.heading,
            excerpt=_excerpt(c.text),
            from_excerpt=_excerpt(old[n].text),
        )
        for n, c in new.items()
        if n in old and old[n].text_hash != c.text_hash
    ]
    same = [ClauseDiffItem(clause_no=n, heading=c.heading, excerpt=_excerpt(c.text))
            for n, c in new.items() if n in old and old[n].text_hash == c.text_hash]  # fmt: skip
    return VersionCompareResponse(
        document_id=did,
        from_version_id=from_version,
        to_version_id=to_version,
        counts=ClauseDiffCounts(
            added=len(added), removed=len(removed), changed=len(changed), same=len(same)
        ),
        added=added,
        removed=removed,
        changed=changed,
        same=same,
    )


@router.post(
    "/clauses/{cid}/translation",
    response_model=TranslationRequestOut,
    status_code=202,
    tags=["documents"],
    responses={403: ERR, 404: ERR, 409: ERR},
)
async def request_translation(cid: UUID, user: OperatorUser, db: Db) -> TranslationRequestOut:
    clause = await db.scalar(select(Clause).where(Clause.id == cid).with_for_update())
    if clause is None:
        raise ApiError(404, CLAUSE_NOT_FOUND, "Clause not found")
    status = await db.scalar(
        select(ClauseTranslation.status).where(
            ClauseTranslation.text_hash == clause.text_hash,
            ClauseTranslation.target_lang == TARGET_LANG,
            ClauseTranslation.prompt_version == current_prompt_version(),
        )
    )
    if clause.language == TARGET_LANG or status not in ("failed", "check_failed"):
        raise ApiError(
            409,
            TRANSLATION_NOT_RETRYABLE,
            "Only a failed or check-failed translation can be requested again",
            {"status": status},
        )
    # The clause row lock above serializes two requests for the same clause.
    active = await db.scalar(
        select(Job.id).where(
            Job.kind == JobKind.CLAUSE_TRANSLATE.value,
            Job.status.in_(("queued", "running")),
            Job.payload["clause_id"].astext == str(cid),
        )
    )
    if active is not None:
        raise ApiError(409, TRANSLATION_ALREADY_QUEUED, "A translation request is already waiting")
    job = Job(kind=JobKind.CLAUSE_TRANSLATE.value, payload={"clause_id": str(cid)})
    db.add(job)
    await db.flush()
    db.add(
        AuditEvent(
            actor=f"user:{user.id}",
            event="clause.translation_requested",
            target=str(cid),
            data={"job_id": str(job.id)},
        )
    )
    await db.commit()
    return TranslationRequestOut(clause_id=cid, job_id=job.id)


@router.patch(
    "/document-versions/{vid}",
    response_model=DocumentVersionOut,
    tags=["documents"],
    responses={403: ERR, 404: ERR, 422: ERR},
)
async def update_version(
    vid: UUID, body: DocumentVersionUpdate, user: OperatorUser, db: Db
) -> DocumentVersionOut:
    version = await db.scalar(
        select(DocumentVersion).where(DocumentVersion.id == vid).with_for_update()
    )
    if version is None:
        raise ApiError(404, VERSION_NOT_FOUND, "Document version not found")
    changes = body.model_dump(exclude_unset=True)
    valid_from = changes.get("valid_from", version.valid_from)
    valid_to = changes.get("valid_to", version.valid_to)
    if valid_from and valid_to and valid_from > valid_to:
        raise ApiError(422, INVALID_VALIDITY, "valid_from must not be after valid_to")
    for field, value in changes.items():
        setattr(version, field, value)
    if changes:
        db.add(
            AuditEvent(
                actor=f"user:{user.id}",
                event="document_version.updated",
                target=str(version.id),
                data={"fields": sorted(changes)},
            )
        )
    await db.commit()
    await db.refresh(version)
    return _version_out(version)


@router.delete(
    "/document-versions/{vid}",
    status_code=204,
    tags=["documents"],
    responses={403: ERR, 404: ERR, 409: ERR},
)
async def delete_version(vid: UUID, user: OperatorUser, db: Db, storage: Storage) -> None:
    version = await db.scalar(
        select(DocumentVersion).where(DocumentVersion.id == vid).with_for_update()
    )
    if version is None:
        raise ApiError(404, VERSION_NOT_FOUND, "Document version not found")
    pinned = await db.scalar(
        select(RunInput.id).where(RunInput.document_version_id == vid).limit(1)
    ) or await db.scalar(
        select(RunInputExclusion.id).where(RunInputExclusion.document_version_id == vid).limit(1)
    )
    if pinned is not None:
        raise ApiError(409, VERSION_PINNED, "A run uses this version, so it cannot be deleted")
    cells = select(ModelCell.id).where(ModelCell.document_version_id == vid)
    if await db.scalar(select(CellMapping.id).where(CellMapping.model_cell_id.in_(cells)).limit(1)):
        raise ApiError(409, VERSION_IN_USE, "A cell mapping points into this version")
    if version.ingest_status == IngestStatus.RUNNING.value:
        raise ApiError(409, VERSION_INGESTING, "The file is being processed; try again later")

    document_id, s3_key = version.document_id, version.s3_key
    label, sha256 = version.version_label, version.sha256
    # Clause children (chunks, refs, labels) go with the clause (FK ondelete, 04 §2.2).
    await db.execute(delete(Clause).where(Clause.document_version_id == vid))
    await db.execute(delete(ModelCell).where(ModelCell.document_version_id == vid))
    await db.execute(delete(ActualSeries).where(ActualSeries.document_version_id == vid))
    await db.execute(delete(OutageEvent).where(OutageEvent.document_version_id == vid))
    await db.execute(
        update(OutageEvent)
        .where(OutageEvent.approval_doc_version_id == vid)
        .values(approval_doc_version_id=None)
    )
    await db.execute(
        update(OutageEvent)
        .where(OutageEvent.notice_doc_version_id == vid)
        .values(notice_doc_version_id=None)
    )
    await db.execute(
        delete(Job).where(
            Job.kind == JobKind.DOCUMENT_INGEST.value,
            Job.payload["document_version_id"].astext == str(vid),
        )
    )
    await db.delete(version)
    await db.flush()
    remaining = await db.scalar(
        select(DocumentVersion.id).where(DocumentVersion.document_id == document_id).limit(1)
    )
    if remaining is None:
        # An empty document has nothing to show and nothing a run could use.
        await db.execute(delete(Document).where(Document.id == document_id))
    db.add(
        AuditEvent(
            actor=f"user:{user.id}",
            event="document_version.deleted",
            target=str(vid),
            data={
                "document_id": str(document_id),
                "version_label": label,
                "sha256": sha256,
            },
        )
    )
    await db.commit()
    try:
        await anyio.to_thread.run_sync(storage.delete, s3_key)
    except Exception:
        # The rows are gone and cannot be restored; an orphan object is logged for cleanup.
        logger.exception("source object delete failed", extra={"version_id": str(vid)})


@router.post(
    "/document-versions/{vid}/ingest:retry",
    response_model=DocumentVersionOut,
    status_code=202,
    tags=["documents"],
    responses={403: ERR, 404: ERR, 409: ERR},
)
async def retry_ingest(vid: UUID, user: OperatorUser, db: Db) -> DocumentVersionOut:
    version = await db.scalar(
        select(DocumentVersion).where(DocumentVersion.id == vid).with_for_update()
    )
    if version is None:
        raise ApiError(404, VERSION_NOT_FOUND, "Document version not found")
    if version.ingest_status != IngestStatus.FAILED.value:
        raise ApiError(
            409,
            INGEST_NOT_FAILED,
            "Only a version whose processing failed can be retried",
            {"ingest_status": version.ingest_status},
        )
    version.ingest_status = IngestStatus.QUEUED.value
    db.add(Job(kind=JobKind.DOCUMENT_INGEST.value, payload={"document_version_id": str(vid)}))
    db.add(
        AuditEvent(
            actor=f"user:{user.id}",
            event="document_version.ingest_retried",
            target=str(vid),
            data={"document_id": str(version.document_id)},
        )
    )
    await db.commit()
    await db.refresh(version)
    return _version_out(version)
