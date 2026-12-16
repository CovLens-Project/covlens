import datetime as dt
from uuid import UUID

from covlens.api.dashboard_view import build_dashboard, due_checks_of, due_items
from covlens.api.routes.projects import Db
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.dashboard import DashboardResponse, DueCheck

router = protected_router


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


@router.get(
    "/dashboard", response_model=DashboardResponse, tags=["dashboard"], responses={422: ERR}
)
async def get_dashboard(db: Db, period: str | None = None) -> DashboardResponse:
    return await build_dashboard(db, _now(), period)


@router.get("/checks/due", response_model=ListResponse[DueCheck], tags=["dashboard"])
async def list_due_checks(db: Db, project_id: UUID | None = None) -> ListResponse[DueCheck]:
    items = due_checks_of(await due_items(db, _now(), project_id))
    return ListResponse[DueCheck](items=items, total=len(items))
