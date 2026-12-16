from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import Query
from sqlalchemy import select

from covlens.api.audit_view import history, run_audit
from covlens.api.errors import ApiError
from covlens.api.routes.projects import Db, Limit, Offset
from covlens.api.routes.runs import RUN_NOT_FOUND
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.audit import AuditResponse, HistoryItem
from covlens.api.schemas.common import ListResponse
from covlens.db.models.runs import Run

router = protected_router


@router.get("/history", response_model=ListResponse[HistoryItem], tags=["audit"])
async def list_history(
    db: Db,
    project_id: UUID | None = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[HistoryItem]:
    items, total = await history(
        db, project_id=project_id, start=from_, end=to, limit=limit, offset=offset
    )
    return ListResponse[HistoryItem](items=items, total=total)


@router.get("/runs/{rid}/audit", response_model=AuditResponse, tags=["audit"], responses={404: ERR})
async def get_audit(rid: UUID, db: Db) -> AuditResponse:
    run = await db.scalar(select(Run).where(Run.id == rid))
    if run is None:
        raise ApiError(404, RUN_NOT_FOUND, "Run not found", {"run_id": str(rid)})
    return await run_audit(db, run)
