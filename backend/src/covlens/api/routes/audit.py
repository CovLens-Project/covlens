from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import Query, Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.projects import Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.audit import AuditResponse, HistoryItem
from covlens.api.schemas.common import ListResponse

router = protected_router


@router.get(
    "/history",
    response_model=ListResponse[HistoryItem],
    tags=["audit"],
    responses={501: ERR},
)
async def list_history(
    request: Request,
    project_id: UUID | None = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[HistoryItem]:
    raise_not_implemented(request)


@router.get("/runs/{rid}/audit", response_model=AuditResponse, tags=["audit"], responses={501: ERR})
async def get_audit(rid: UUID, request: Request) -> AuditResponse:
    raise_not_implemented(request)
