from uuid import UUID

from fastapi import Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.projects import Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.reports import (
    Publication,
    PublishRequest,
    PublishResponse,
    ReportDraft,
    ReportDraftPutRequest,
    ReportListItem,
)

router = protected_router


@router.get(
    "/runs/{rid}/report-draft",
    response_model=ReportDraft,
    tags=["reports"],
    responses={501: ERR},
)
async def get_report_draft(rid: UUID, request: Request) -> ReportDraft:
    raise_not_implemented(request)


@router.put(
    "/runs/{rid}/report-draft",
    response_model=ReportDraft,
    tags=["reports"],
    responses={409: ERR, 501: ERR},
)
async def put_report_draft(rid: UUID, body: ReportDraftPutRequest, request: Request) -> ReportDraft:
    raise_not_implemented(request)


@router.post(
    "/runs/{rid}:publish",
    response_model=PublishResponse,
    status_code=202,
    tags=["reports"],
    responses={409: ERR, 501: ERR},
)
async def publish_run(rid: UUID, body: PublishRequest, request: Request) -> PublishResponse:
    raise_not_implemented(request)


@router.get(
    "/reports",
    response_model=ListResponse[ReportListItem],
    tags=["reports"],
    responses={501: ERR},
)
async def list_reports(
    request: Request,
    project_id: UUID | None = None,
    published: bool | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[ReportListItem]:
    raise_not_implemented(request)


@router.get(
    "/publications/{pubid}",
    response_model=Publication,
    tags=["reports"],
    responses={501: ERR},
)
async def get_publication(pubid: UUID, request: Request) -> Publication:
    raise_not_implemented(request)
