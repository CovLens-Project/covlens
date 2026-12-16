from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select

from covlens.api.errors import ApiError, raise_not_implemented
from covlens.api.routes.projects import Db, Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.run_view import (
    finding_detail,
    finding_rows_from,
    finding_select,
    has_flag,
    run_detail,
    run_summaries,
)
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
from covlens.db.models.findings import Finding
from covlens.db.models.runs import Run
from covlens.domain.types import Flag, RunStatus, Verdict

RUN_NOT_FOUND = "RUN_NOT_FOUND"
FINDING_NOT_FOUND = "FINDING_NOT_FOUND"
# `type` filters on which comparison a finding holds a result for (05 §2.4, wireframe 31).
_TYPE_COLUMNS = {
    "consistency": Finding.consistency,
    "compliance": Finding.compliance,
    "deviation": Finding.deviation,
}

router = protected_router

# `/runs:preview` and `/runs/{rid}:verb` are literal-suffix paths. `rid` is a UUID so a
# colon suffix can never be swallowed by `/runs/{rid}` (and registration order puts
# them first anyway).


@router.get("/runs", response_model=ListResponse[RunSummary], tags=["runs"])
async def list_runs(
    db: Db,
    project_id: UUID | None = None,
    status: RunStatus | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[RunSummary]:
    where = []
    if project_id is not None:
        where.append(Run.project_id == project_id)
    if status is not None:
        where.append(Run.status == status.value)
    total = await db.scalar(select(func.count()).select_from(Run).where(*where)) or 0
    runs = (
        await db.scalars(
            select(Run)
            .where(*where)
            .order_by(Run.created_at.desc(), Run.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ListResponse[RunSummary](items=await run_summaries(db, list(runs)), total=total)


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


async def _run(db: Db, rid: UUID) -> Run:
    run = await db.scalar(select(Run).where(Run.id == rid))
    if run is None:
        raise ApiError(404, RUN_NOT_FOUND, "Run not found")
    return run


@router.get("/runs/{rid:uuid}", response_model=RunDetail, tags=["runs"], responses={404: ERR})
async def get_run(rid: UUID, db: Db) -> RunDetail:
    return await run_detail(db, await _run(db, rid))


@router.get(
    "/runs/{rid}/findings",
    response_model=ListResponse[FindingRow],
    tags=["findings"],
    responses={404: ERR, 422: ERR},
)
async def list_findings(
    rid: UUID,
    db: Db,
    input_set_id: UUID | None = None,
    type: str | None = None,
    state: str | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[FindingRow]:
    run = await _run(db, rid)
    # Default is the current round (05 §2.4); a run with no round yet has no rows.
    round_id = input_set_id or run.current_input_set_id
    where = [Finding.run_id == run.id, Finding.input_set_id == round_id]
    if type:
        column = _TYPE_COLUMNS.get(type)
        if column is None:
            raise ApiError(422, "INVALID_FILTER", "Unknown type", {"type": type})
        where.append(column.is_not(None))
    if state:
        # `state` is a verdict, or a flag such as human_check (the table's summary buttons).
        if state in {v.value for v in Verdict}:
            where.append(Finding.verdict == state)
        elif state in {f.value for f in Flag}:
            where.append(has_flag(state))
        else:
            raise ApiError(422, "INVALID_FILTER", "Unknown state", {"state": state})
    total = await db.scalar(select(func.count()).select_from(Finding).where(*where)) or 0
    rows = (
        await db.execute(
            finding_select()
            .where(*where)
            .order_by(Finding.stage, Finding.item_key, Finding.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ListResponse[FindingRow](items=finding_rows_from(list(rows)), total=total)


@router.get(
    "/findings/{fid}", response_model=FindingDetail, tags=["findings"], responses={404: ERR}
)
async def get_finding(fid: UUID, db: Db) -> FindingDetail:
    row = (await db.execute(finding_select().where(Finding.id == fid))).first()
    if row is None:
        raise ApiError(404, FINDING_NOT_FOUND, "Finding not found")
    (summary,) = finding_rows_from([tuple(row)])
    return await finding_detail(db, summary, row[0])
