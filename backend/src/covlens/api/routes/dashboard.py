from fastapi import Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.dashboard import DashboardResponse

router = protected_router


@router.get(
    "/dashboard", response_model=DashboardResponse, tags=["dashboard"], responses={501: ERR}
)
async def get_dashboard(request: Request, period: str | None = None) -> DashboardResponse:
    raise_not_implemented(request)
