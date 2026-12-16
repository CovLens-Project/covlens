from typing import Annotated
from uuid import UUID

from fastapi import Query, Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.projects import ProjectDetail, ProjectSummary

router = protected_router
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]


@router.get(
    "/projects",
    response_model=ListResponse[ProjectSummary],
    tags=["projects"],
    responses={501: ERR},
)
async def list_projects(
    request: Request, limit: Limit = 100, offset: Offset = 0
) -> ListResponse[ProjectSummary]:
    raise_not_implemented(request)


@router.get(
    "/projects/{pid}", response_model=ProjectDetail, tags=["projects"], responses={501: ERR}
)
async def get_project(pid: UUID, request: Request) -> ProjectDetail:
    raise_not_implemented(request)
