from typing import Annotated
from uuid import UUID

from fastapi import Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.deps import get_db
from covlens.api.errors import ApiError, raise_not_implemented
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.projects import (
    ActualSnapshot,
    LatestRunBrief,
    ProjectCreate,
    ProjectDetail,
    ProjectSummary,
    ProjectUpdate,
)
from covlens.api.security import require_role
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Document
from covlens.db.models.runs import Run, RunStep
from covlens.domain.types import Role

router = protected_router
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]
Db = Annotated[AsyncSession, Depends(get_db)]
OperatorUser = Annotated[User, Depends(require_role(Role.OPERATOR))]

PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"


async def _latest_runs(db: AsyncSession, project_ids: list[UUID]) -> dict[UUID, LatestRunBrief]:
    if not project_ids:
        return {}
    runs = (
        await db.scalars(
            select(Run)
            .where(Run.project_id.in_(project_ids))
            .ext(distinct_on(Run.project_id))
            .order_by(Run.project_id, Run.created_at.desc(), Run.id.desc())
        )
    ).all()
    # Runs have no updated_at column; the latest step activity is the best signal (04 §2.3).
    touched = {
        row.run_id: row.touched
        for row in (
            await db.execute(
                select(
                    RunStep.run_id,
                    func.max(func.coalesce(RunStep.ended_at, RunStep.started_at)).label("touched"),
                )
                .where(RunStep.run_id.in_([r.id for r in runs]))
                .group_by(RunStep.run_id)
            )
        ).all()
    }
    out: dict[UUID, LatestRunBrief] = {}
    for run in runs:
        updated = max(run.created_at, touched.get(run.id) or run.created_at)
        out[run.project_id] = LatestRunBrief(
            id=run.id,
            run_no=run.run_no,
            status=run.status,
            period_start=run.period_start,
            period_end=run.period_end,
            updated_at=updated,
        )
    return out


@router.get("/projects", response_model=ListResponse[ProjectSummary], tags=["projects"])
async def list_projects(
    db: Db, limit: Limit = 100, offset: Offset = 0
) -> ListResponse[ProjectSummary]:
    total = await db.scalar(select(func.count()).select_from(Project)) or 0
    projects = (
        await db.scalars(select(Project).order_by(Project.code).limit(limit).offset(offset))
    ).all()
    latest = await _latest_runs(db, [p.id for p in projects])
    items = [
        ProjectSummary(
            id=p.id, code=p.code, name=p.name, language=p.language, latest_run=latest.get(p.id)
        )
        for p in projects
    ]
    return ListResponse[ProjectSummary](items=items, total=total)


@router.get(
    "/projects/{pid}", response_model=ProjectDetail, tags=["projects"], responses={404: ERR}
)
async def get_project(pid: UUID, db: Db) -> ProjectDetail:
    project = await db.scalar(select(Project).where(Project.id == pid))
    if project is None:
        raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")
    latest = await _latest_runs(db, [project.id])
    count = (
        await db.scalar(
            select(func.count()).select_from(Document).where(Document.project_id == pid)
        )
        or 0
    )
    return ProjectDetail(
        id=project.id,
        code=project.code,
        name=project.name,
        language=project.language,
        latest_run=latest.get(project.id),
        auto_publish=project.auto_publish,
        document_count=count,
    )


@router.get(
    "/projects/{pid}/actuals",
    response_model=ListResponse[ActualSnapshot],
    tags=["projects"],
    responses={404: ERR, 501: ERR},
)
async def list_actuals(pid: UUID, request: Request) -> ListResponse[ActualSnapshot]:
    raise_not_implemented(request)


@router.post(
    "/projects",
    response_model=ProjectDetail,
    status_code=201,
    tags=["projects"],
    responses={409: ERR, 501: ERR},
)
async def create_project(
    body: ProjectCreate, request: Request, user: OperatorUser
) -> ProjectDetail:
    raise_not_implemented(request)


@router.patch(
    "/projects/{pid}",
    response_model=ProjectDetail,
    tags=["projects"],
    responses={404: ERR, 501: ERR},
)
async def update_project(
    pid: UUID, body: ProjectUpdate, request: Request, user: OperatorUser
) -> ProjectDetail:
    raise_not_implemented(request)
