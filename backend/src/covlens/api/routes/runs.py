from uuid import UUID

from fastapi import Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.projects import Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.findings import FindingDetail, FindingRow
from covlens.api.schemas.review import ResumeResponse
from covlens.api.schemas.runs import (
    RunCreateResponse,
    RunDetail,
    RunPreviewResponse,
    RunRequest,
    RunSummary,
)
from covlens.domain.types import RunStatus

router = protected_router

# `/runs:preview` and `/runs/{rid}:verb` are literal-suffix paths. `rid` is a UUID so a
# colon suffix can never be swallowed by `/runs/{rid}` (and registration order puts
# them first anyway).


@router.get("/runs", response_model=ListResponse[RunSummary], tags=["runs"], responses={501: ERR})
async def list_runs(
    request: Request,
    project_id: UUID | None = None,
    status: RunStatus | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[RunSummary]:
    raise_not_implemented(request)


@router.post(
    "/runs:preview", response_model=RunPreviewResponse, tags=["runs"], responses={501: ERR}
)
async def preview_run(body: RunRequest, request: Request) -> RunPreviewResponse:
    raise_not_implemented(request)


@router.post(
    "/runs",
    response_model=RunCreateResponse,
    status_code=201,
    tags=["runs"],
    responses={200: {"model": RunCreateResponse, "description": "Active run exists"}, 501: ERR},
)
async def create_run(body: RunRequest, request: Request) -> RunCreateResponse:
    raise_not_implemented(request)


@router.post(
    "/runs/{rid}:resume-after-supplement",
    response_model=ResumeResponse,
    status_code=202,
    tags=["runs"],
    responses={409: ERR, 501: ERR},
)
async def resume_after_supplement(rid: UUID, request: Request) -> ResumeResponse:
    raise_not_implemented(request)


@router.get("/runs/{rid:uuid}", response_model=RunDetail, tags=["runs"], responses={501: ERR})
async def get_run(rid: UUID, request: Request) -> RunDetail:
    raise_not_implemented(request)


@router.get(
    "/runs/{rid}/findings",
    response_model=ListResponse[FindingRow],
    tags=["findings"],
    responses={501: ERR},
)
async def list_findings(
    rid: UUID,
    request: Request,
    input_set_id: UUID | None = None,
    type: str | None = None,
    state: str | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[FindingRow]:
    raise_not_implemented(request)


@router.get(
    "/findings/{fid}", response_model=FindingDetail, tags=["findings"], responses={501: ERR}
)
async def get_finding(fid: UUID, request: Request) -> FindingDetail:
    raise_not_implemented(request)
