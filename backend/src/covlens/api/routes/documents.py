from typing import Annotated
from uuid import UUID

from fastapi import Query, Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.projects import Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.documents import (
    ClauseOut,
    DocumentDetail,
    DocumentOut,
    DocumentRegisterRequest,
    DocumentVersionOut,
    PageImageResponse,
    UploadRequest,
    UploadResponse,
)

router = protected_router


@router.get(
    "/projects/{pid}/documents",
    response_model=ListResponse[DocumentOut],
    tags=["documents"],
    responses={501: ERR},
)
async def list_documents(
    pid: UUID,
    request: Request,
    folder: str | None = None,
    q: str | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[DocumentOut]:
    raise_not_implemented(request)


@router.post(
    "/uploads",
    response_model=UploadResponse,
    status_code=201,
    tags=["documents"],
    responses={501: ERR},
)
async def create_upload(body: UploadRequest, request: Request) -> UploadResponse:
    raise_not_implemented(request)


@router.post(
    "/projects/{pid}/documents",
    response_model=DocumentVersionOut,
    status_code=201,
    tags=["documents"],
    responses={501: ERR},
)
async def register_document(
    pid: UUID, body: DocumentRegisterRequest, request: Request
) -> DocumentVersionOut:
    raise_not_implemented(request)


@router.get(
    "/documents/{did}", response_model=DocumentDetail, tags=["documents"], responses={501: ERR}
)
async def get_document(did: UUID, request: Request) -> DocumentDetail:
    raise_not_implemented(request)


@router.get(
    "/document-versions/{vid}/clauses",
    response_model=ListResponse[ClauseOut],
    tags=["documents"],
    responses={501: ERR},
)
async def list_clauses(
    vid: UUID,
    request: Request,
    q: str | None = None,
    page: Annotated[int | None, Query(ge=1)] = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[ClauseOut]:
    raise_not_implemented(request)


@router.get(
    "/document-versions/{vid}/pages/{n}",
    response_model=PageImageResponse,
    tags=["documents"],
    responses={501: ERR},
)
async def get_page_image(vid: UUID, n: int, request: Request) -> PageImageResponse:
    raise_not_implemented(request)
