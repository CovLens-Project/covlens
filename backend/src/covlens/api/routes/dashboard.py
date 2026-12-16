from uuid import UUID

from fastapi import Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.dashboard import DashboardResponse, DueCheck

router = protected_router


@router.get(
    "/dashboard", response_model=DashboardResponse, tags=["dashboard"], responses={501: ERR}
)
async def get_dashboard(request: Request, period: str | None = None) -> DashboardResponse:
    raise_not_implemented(request)


@router.get(
    "/checks/due",
    response_model=ListResponse[DueCheck],
    tags=["dashboard"],
    responses={501: ERR},
)
async def list_due_checks(
    request: Request, project_id: UUID | None = None
) -> ListResponse[DueCheck]:
    raise_not_implemented(request)
