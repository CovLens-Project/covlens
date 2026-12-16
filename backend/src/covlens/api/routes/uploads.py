"""POST /uploads: issue a signed PUT URL after checking size and type (05 §3, D-15)."""

import datetime as dt
import logging
import uuid
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.deps import get_db
from covlens.api.errors import ApiError
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.documents import MAX_UPLOAD_BYTES, UploadRequest, UploadResponse
from covlens.api.security import require_role
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Upload
from covlens.domain.types import Role
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage, sanitize_filename, upload_key

logger = logging.getLogger(__name__)

router = protected_router

OperatorUser = Annotated[User, Depends(require_role(Role.OPERATOR))]

FILE_TOO_LARGE = "FILE_TOO_LARGE"
UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
INVALID_FILENAME = "INVALID_FILENAME"
PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"

# 05 §3 allow-list. Extension and MIME must both match; browsers disagree on some CSV/ZIP types.
ALLOWED_MIME_BY_EXT: dict[str, frozenset[str]] = {
    "pdf": frozenset({"application/pdf"}),
    "docx": frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
    "xlsx": frozenset({"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}),
    "xlsm": frozenset({"application/vnd.ms-excel.sheet.macroenabled.12"}),
    "csv": frozenset({"text/csv", "application/csv", "application/vnd.ms-excel"}),
    "json": frozenset({"application/json"}),
    "zip": frozenset({"application/zip", "application/x-zip-compressed"}),
}


def get_storage(request: Request) -> S3Storage:
    """Created on first use; tests override this dependency."""
    state = request.app.state
    storage: S3Storage | None = getattr(state, "storage", None)
    if storage is None:
        storage = S3Storage.from_settings(get_settings())
        state.storage = storage
    return storage


Storage = Annotated[S3Storage, Depends(get_storage)]


def check_file_type(filename: str, mime: str) -> None:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    base_mime = mime.split(";", 1)[0].strip().lower()
    allowed = ALLOWED_MIME_BY_EXT.get(ext)
    if allowed is None or base_mime not in allowed:
        raise ApiError(
            422,
            UNSUPPORTED_FILE_TYPE,
            "File type is not allowed",
            {
                "extension": ext,
                "mime": base_mime,
                "allowed_extensions": sorted(ALLOWED_MIME_BY_EXT),
            },
        )


@router.post(
    "/uploads",
    response_model=UploadResponse,
    status_code=201,
    tags=["documents"],
    responses={404: ERR, 413: ERR, 422: ERR},
)
async def create_upload(
    body: UploadRequest,
    user: OperatorUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Storage,
) -> UploadResponse:
    if body.size > MAX_UPLOAD_BYTES:
        raise ApiError(
            413,
            FILE_TOO_LARGE,
            "File exceeds the upload size limit",
            {"max_bytes": MAX_UPLOAD_BYTES, "size": body.size},
        )
    try:
        filename = sanitize_filename(body.filename)
    except ValueError:
        raise ApiError(422, INVALID_FILENAME, "Filename is not usable") from None
    check_file_type(filename, body.mime)

    project = await db.scalar(select(Project).where(Project.id == body.project_id))
    if project is None:
        raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")

    upload_id = uuid.uuid4()
    key = upload_key(project.code, str(upload_id), filename)
    signed = storage.presign_put(key, body.mime)
    expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=signed.expires_s)
    db.add(
        Upload(
            id=upload_id,
            project_id=project.id,
            s3_key=key,
            filename=filename,
            size=body.size,
            mime=body.mime,
            issued_by=user.id,
            expires_at=expires_at,
        )
    )
    await db.commit()
    logger.info("upload issued", extra={"upload_id": str(upload_id), "project_id": str(project.id)})
    return UploadResponse(
        upload_id=upload_id, url=signed.url, headers=signed.headers, expires_at=expires_at
    )


__all__ = ["OperatorUser", "Storage", "get_storage", "router"]
