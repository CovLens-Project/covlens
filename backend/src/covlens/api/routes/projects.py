import datetime as dt
from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Query
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.deps import get_db
from covlens.api.errors import ApiError
from covlens.api.project_view import detail_of, figures_for, summary_of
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
from covlens.api.security import ensure_role, require_role
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import ActualSeries, Document, DocumentVersion
from covlens.db.models.records import AuditEvent
from covlens.db.models.runs import Run, RunStep
from covlens.domain.types import ActualNature, Role

router = protected_router
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]
Db = Annotated[AsyncSession, Depends(get_db)]
OperatorUser = Annotated[User, Depends(require_role(Role.OPERATOR))]

PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"
_PLAIN_FIELDS = frozenset(
    {
        "name", "language", "timezone", "description", "owner", "reviewer",
        "check_cycle", "auto_publish", "archived",
    }
)  # fmt: skip
# Columns that are NOT NULL, or that the screen requires; `null` in a PATCH is an error.
_NOT_NULLABLE = frozenset(
    {"name", "language", "profile", "timezone", "owner", "check_cycle", "auto_publish", "archived"}
)


def _today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


PROJECT_CODE_TAKEN = "PROJECT_CODE_TAKEN"
# New assets have no reviewed clause profile yet; they share the generic one (domain/projects).
GENERIC_CONFIG_KEY = "generic"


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
    # The contract has no archived filter: archived assets stay in the list with their flag.
    total = await db.scalar(select(func.count()).select_from(Project)) or 0
    projects = (
        await db.scalars(select(Project).order_by(Project.code).limit(limit).offset(offset))
    ).all()
    ids = [p.id for p in projects]
    latest = await _latest_runs(db, ids)
    figures = await figures_for(db, ids, latest, _today())
    items = [summary_of(p, latest.get(p.id), figures[p.id]) for p in projects]
    return ListResponse[ProjectSummary](items=items, total=total)


async def _detail(db: AsyncSession, project: Project) -> ProjectDetail:
    latest = await _latest_runs(db, [project.id])
    figures = await figures_for(db, [project.id], latest, _today())
    return detail_of(project, latest.get(project.id), figures[project.id])


async def _load(db: AsyncSession, pid: UUID) -> Project:
    project = await db.scalar(select(Project).where(Project.id == pid))
    if project is None:
        raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")
    return project


@router.get(
    "/projects/{pid}", response_model=ProjectDetail, tags=["projects"], responses={404: ERR}
)
async def get_project(pid: UUID, db: Db) -> ProjectDetail:
    return await _detail(db, await _load(db, pid))


@router.get(
    "/projects/{pid}/actuals",
    response_model=ListResponse[ActualSnapshot],
    tags=["projects"],
    responses={404: ERR},
)
async def list_actuals(pid: UUID, db: Db) -> ListResponse[ActualSnapshot]:
    await _load(db, pid)
    first, last = func.min(ActualSeries.ts), func.max(ActualSeries.ts)
    rows = (
        await db.execute(
            select(
                DocumentVersion.id,
                Document.id,
                Document.title,
                DocumentVersion.version_label,
                DocumentVersion.ingest_status,
                first,
                last,
                func.array_agg(func.distinct(ActualSeries.unit)),
            )
            .join(DocumentVersion, DocumentVersion.id == ActualSeries.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Document.project_id == pid)
            .group_by(DocumentVersion.id, Document.id)
            .order_by(last.desc(), DocumentVersion.id)
        )
    ).all()
    items = [
        ActualSnapshot(
            id=version_id,
            title=title,
            # The series carries no calendar of its own: the covered dates (UTC) are the label.
            period_label=f"{start.astimezone(dt.UTC).date()}/{end.astimezone(dt.UTC).date()}",
            nature=ActualNature.ACTUAL,
            version=label,
            unit=", ".join(sorted(u for u in units if u)),
            validation=ingest_status,
            document_id=document_id,
        )
        for version_id, document_id, title, label, ingest_status, start, end, units in rows
    ]
    return ListResponse[ActualSnapshot](items=items, total=len(items))


@router.post(
    "/projects",
    response_model=ProjectDetail,
    status_code=201,
    tags=["projects"],
    responses={403: ERR, 409: ERR},
)
async def create_project(body: ProjectCreate, db: Db, user: OperatorUser) -> ProjectDetail:
    if body.auto_publish:
        # 05 §3: turning on automatic publishing is a reviewer decision.
        ensure_role(user, Role.REVIEWER)
    taken = await db.scalar(select(Project.id).where(func.lower(Project.code) == body.code.lower()))
    if taken is not None:
        raise ApiError(409, PROJECT_CODE_TAKEN, "Project code is already in use")
    project = Project(
        code=body.code,
        name=body.name,
        language=body.language,
        config_key=GENERIC_CONFIG_KEY,
        auto_publish=body.auto_publish,
        asset_type=body.profile.asset_type.value,
        capacity_value=Decimal(str(body.profile.capacity.value)),
        capacity_unit=body.profile.capacity.unit,
        strategy=body.profile.strategy.value,
        country=body.profile.country.value,
        timezone=body.timezone,
        description=body.description,
        owner=body.owner,
        reviewer=body.reviewer,
        check_cycle=body.check_cycle.value,
    )
    db.add(project)
    try:
        await db.flush()
    except IntegrityError:
        # Two requests with the same code raced past the check above; the unique index decides.
        await db.rollback()
        raise ApiError(409, PROJECT_CODE_TAKEN, "Project code is already in use") from None
    db.add(
        AuditEvent(
            actor=str(user.id), event="project.created", target=str(project.id),
            data={"code": project.code},
        )
    )  # fmt: skip
    await db.commit()
    return await _detail(db, project)


@router.patch(
    "/projects/{pid}",
    response_model=ProjectDetail,
    tags=["projects"],
    responses={403: ERR, 404: ERR},
)
async def update_project(
    pid: UUID, body: ProjectUpdate, db: Db, user: OperatorUser
) -> ProjectDetail:
    project = await _load(db, pid)
    changes = body.model_dump(exclude_unset=True)
    if "auto_publish" in changes and changes["auto_publish"] != project.auto_publish:
        ensure_role(user, Role.REVIEWER)
    # Only columns on the project row change: rules, approvals and runs are never touched.
    for field, value in changes.items():
        if value is None and field in _NOT_NULLABLE:
            raise ApiError(
                422, "FIELD_NOT_NULLABLE", f"{field} cannot be cleared", {"field": field}
            )
    profile = body.profile
    if profile is not None:
        project.asset_type = profile.asset_type.value
        project.capacity_value = Decimal(str(profile.capacity.value))
        project.capacity_unit = profile.capacity.unit
        project.strategy = profile.strategy.value
        project.country = profile.country.value
    for field in _PLAIN_FIELDS & changes.keys():
        value = getattr(body, field)
        setattr(project, field, value.value if isinstance(value, StrEnum) else value)
    if changes:
        db.add(
            AuditEvent(
                actor=str(user.id), event="project.updated", target=str(project.id),
                data={"fields": sorted(changes), "archived": project.archived},
            )
        )  # fmt: skip
    await db.commit()
    return await _detail(db, project)
