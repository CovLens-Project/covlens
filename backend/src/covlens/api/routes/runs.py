import logging
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from covlens.api.errors import ApiError
from covlens.api.routes.projects import PROJECT_NOT_FOUND, Db, Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.routes.uploads import OperatorUser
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
    CoverageResponse,
    CoverageSlot,
    CoverageType,
    MarketSnapshotOut,
    RetryResponse,
    RunCreateResponse,
    RunDetail,
    RunExclusion,
    RunInput,
    RunPreviewResponse,
    RunRequest,
    RunSummary,
    VersionConflict,
)
from covlens.db.models import AuditEvent, Document, DocumentVersion, Project, ReviewDecision
from covlens.db.models.findings import Finding
from covlens.db.models.rules import CoverageReport
from covlens.db.models.runs import ACTIVE_RUN_STATUSES, Job, MarketSnapshot, Run
from covlens.domain.types import DocumentRole, Flag, JobKind, ResumeRoute, RunStatus, Verdict
from covlens.graph.intake_plan import plan_intake
from covlens.graph.state import ResumePayload

logger = logging.getLogger(__name__)

RUN_NOT_FOUND = "RUN_NOT_FOUND"
INVALID_PERIOD = "INVALID_PERIOD"
INVALID_TIMEZONE = "INVALID_TIMEZONE"
FINDING_NOT_FOUND = "FINDING_NOT_FOUND"
RUN_NOT_WAITING_SUPPLEMENT = "RUN_NOT_WAITING_SUPPLEMENT"
SUPPLEMENT_NOT_RECORDED = "SUPPLEMENT_NOT_RECORDED"
RUN_NOT_FAILED = "RUN_NOT_FAILED"
COVERAGE_NOT_FOUND = "COVERAGE_NOT_FOUND"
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


def _validate_period(body: RunRequest) -> None:
    if body.period.start > body.period.end:
        raise ApiError(422, INVALID_PERIOD, "period.start must not be after period.end")
    try:
        ZoneInfo(body.period.tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ApiError(
            422, INVALID_TIMEZONE, "period.tz is not an IANA time zone", {"tz": body.period.tz}
        ) from None


async def _require_project(db: Db, project_id: UUID) -> None:
    if await db.scalar(select(Project.id).where(Project.id == project_id)) is None:
        raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")


@router.post(
    "/runs:preview",
    response_model=RunPreviewResponse,
    tags=["runs"],
    responses={404: ERR, 422: ERR},
)
async def preview_run(body: RunRequest, db: Db, user: OperatorUser) -> RunPreviewResponse:
    _validate_period(body)
    await _require_project(db, body.project_id)
    # Same function the intake node uses, so the screen and the run pick the same versions.
    plan = await plan_intake(db, body.project_id, body.reference_date)

    # One query for every version named in the plan, not one per document.
    ids = {i.document_version_id for i in plan.inputs} | {
        e.document_version_id for e in plan.exclusions
    }
    rows = (
        await db.execute(
            select(DocumentVersion, Document.title)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.id.in_(ids))
        )
    ).all()
    versions = {v.id: (v, title) for v, title in rows}
    return RunPreviewResponse(
        inputs=[
            RunInput(
                role=DocumentRole(i.role),
                title=versions[i.document_version_id][1],
                version_label=versions[i.document_version_id][0].version_label,
                is_mock=versions[i.document_version_id][0].is_mock,
                sha256=i.sha256,
            )
            for i in plan.inputs
        ],
        exclusions=[
            RunExclusion(
                title=versions[e.document_version_id][1],
                version_label=versions[e.document_version_id][0].version_label,
                reason=e.reason,
            )
            for e in plan.exclusions
        ],
        missing=plan.missing_roles,
        version_conflicts=[
            VersionConflict(role=DocumentRole(c.role), candidate_version_ids=c.version_ids)
            for c in plan.conflicts
        ],
        warnings=[],
    )


async def _active_run(db: Db, body: RunRequest) -> Run | None:
    return await db.scalar(
        select(Run).where(
            Run.project_id == body.project_id,
            Run.period_start == body.period.start,
            Run.period_end == body.period.end,
            Run.status.in_([s.value for s in ACTIVE_RUN_STATUSES]),
        )
    )


@router.post(
    "/runs",
    response_model=RunCreateResponse,
    status_code=201,
    tags=["runs"],
    responses={
        200: {"model": RunCreateResponse, "description": "Active run exists"},
        404: ERR,
        422: ERR,
    },
)
async def create_run(
    body: RunRequest, db: Db, user: OperatorUser, response: Response
) -> RunCreateResponse:
    _validate_period(body)
    await _require_project(db, body.project_id)

    async def existing(run: Run) -> RunCreateResponse:
        response.status_code = 200
        return RunCreateResponse(run=await run_detail(db, run), existing=True)

    if (active := await _active_run(db, body)) is not None:
        return await existing(active)

    try:
        # Lock the project row so two concurrent intakes cannot take the same run number.
        project = await db.scalar(
            select(Project).where(Project.id == body.project_id).with_for_update()
        )
        if project is None:
            raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")
        count = (
            await db.scalar(
                select(func.count()).select_from(Run).where(Run.project_id == project.id)
            )
            or 0
        )
        parent_id = await db.scalar(
            select(Run.id)
            .where(
                Run.project_id == project.id,
                Run.period_start == body.period.start,
                Run.period_end == body.period.end,
            )
            .order_by(Run.created_at.desc(), Run.id.desc())
            .limit(1)
        )
        run = Run(
            project_id=project.id,
            run_no=f"{project.code}-R{count + 1}",
            period_start=body.period.start,
            period_end=body.period.end,
            tz=body.period.tz,
            reference_date=body.reference_date,
            status=RunStatus.QUEUED.value,
            missing=[],
            requested_by=user.id,
            parent_run_id=parent_id,
            reason=body.reason.value if body.reason else None,
        )
        db.add(run)
        await db.flush()
        db.add(Job(kind=JobKind.RUN_START.value, run_id=run.id, payload={"run_id": str(run.id)}))
        await db.commit()
    except IntegrityError:
        # Lost the race against another intake of the same period (SR-02).
        await db.rollback()
        if (active := await _active_run(db, body)) is None:
            raise
        return await existing(active)

    logger.info(
        "run created",
        extra={"run_id": str(run.id), "project_id": str(project.id), "run_no": run.run_no},
    )
    await db.refresh(run)
    return RunCreateResponse(run=await run_detail(db, run), existing=False)


@router.post(
    "/runs/{rid}:resume-after-supplement",
    response_model=ResumeResponse,
    tags=["runs"],
    responses={404: ERR, 409: ERR},
)
async def resume_after_supplement(rid: UUID, db: Db, user: OperatorUser) -> ResumeResponse:
    run = await db.scalar(select(Run).where(Run.id == rid).with_for_update())
    if run is None:
        raise ApiError(404, RUN_NOT_FOUND, "Run not found")
    if run.status != RunStatus.WAITING_SUPPLEMENT.value:
        raise ApiError(
            409, RUN_NOT_WAITING_SUPPLEMENT, "Run is not waiting for a supplement",
            {"status": run.status},
        )  # fmt: skip
    # Whether new material was registered is not checked here: the screen offers this call
    # only after the upload (05 §2.5).
    submitted = await db.scalar(
        select(AuditEvent)
        .where(AuditEvent.run_id == run.id, AuditEvent.event == "review_submitted")
        .order_by(AuditEvent.at.desc(), AuditEvent.created_at.desc())
        .limit(1)
    )
    decision_ids = (
        [UUID(i) for i in ((submitted.data or {}).get("decision_ids") or [])] if submitted else []
    )
    reviewer_id = (
        await db.scalar(
            select(ReviewDecision.reviewer_id)
            .where(ReviewDecision.id.in_(decision_ids))
            .order_by(ReviewDecision.created_at, ReviewDecision.id)
            .limit(1)
        )
        if decision_ids
        else None
    )
    if reviewer_id is None:
        raise ApiError(409, SUPPLEMENT_NOT_RECORDED, "No submitted review decisions to resume from")
    payload = ResumePayload(
        route=ResumeRoute.SUPPLEMENT.value, decision_ids=decision_ids, reviewer_id=reviewer_id
    )
    db.add(
        Job(
            kind=JobKind.RUN_RESUME.value,
            run_id=run.id,
            payload={"run_id": str(run.id), **payload.model_dump(mode="json")},
        )
    )
    run.status = RunStatus.QUEUED.value
    db.add(
        AuditEvent(
            run_id=run.id,
            actor=f"user:{user.id}",
            event="supplement_resumed",
            target=str(run.id),
            data={"decision_ids": [str(i) for i in decision_ids]},
        )
    )
    await db.commit()
    return ResumeResponse(status=RunStatus.QUEUED)


@router.post(
    "/runs/{rid}:retry",
    response_model=RetryResponse,
    tags=["runs"],
    responses={404: ERR, 409: ERR},
)
async def retry_run(rid: UUID, db: Db, user: OperatorUser) -> RetryResponse:
    run = await db.scalar(select(Run).where(Run.id == rid).with_for_update())
    if run is None:
        raise ApiError(404, RUN_NOT_FOUND, "Run not found")
    if run.status != RunStatus.FAILED.value:
        raise ApiError(409, RUN_NOT_FAILED, "Run has not failed", {"status": run.status})
    # `run.start` with `retry` makes the worker continue from the last checkpoint instead of
    # building a fresh state (D-48).
    db.add(
        Job(
            kind=JobKind.RUN_START.value,
            run_id=run.id,
            payload={"run_id": str(run.id), "retry": True},
        )
    )
    run.status = RunStatus.QUEUED.value
    db.add(
        AuditEvent(
            run_id=run.id,
            actor=f"user:{user.id}",
            event="run_retried",
            target=str(run.id),
            data={},
        )
    )
    await db.commit()
    return RetryResponse(status=RunStatus.QUEUED)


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


@router.get(
    "/runs/{rid}/coverage",
    response_model=CoverageResponse,
    tags=["runs"],
    responses={404: ERR},
)
async def get_coverage(rid: UUID, db: Db) -> CoverageResponse:
    run = await _run(db, rid)
    # The current round's report; a run still before its first round has the latest one.
    query = select(CoverageReport).where(CoverageReport.run_id == run.id)
    if run.current_input_set_id is not None:
        query = query.where(CoverageReport.input_set_id == run.current_input_set_id)
    report = await db.scalar(query.order_by(CoverageReport.created_at.desc()).limit(1))
    if report is None:
        raise ApiError(404, COVERAGE_NOT_FOUND, "Coverage report not found")
    return CoverageResponse(
        run_id=run.id,
        input_set_id=report.input_set_id,
        slot_template_version=report.slot_template_version,
        created_at=report.created_at,
        types=[
            CoverageType(
                clause_type=clause_type,
                always_extract=bool(entry.get("always_extract")),
                labelled_clauses=int(entry.get("labelled_clauses", 0)),
                has_rule=bool(entry.get("has_rule")),
                missing=bool(entry.get("missing")),
                confirmed_absent=bool(entry.get("confirmed_absent")),
                slots=[
                    CoverageSlot(
                        slot_key=slot["slot_key"],
                        status=slot["status"],
                        rule_version_id=slot.get("rule_version_id"),
                        reason=slot.get("reason"),
                    )
                    for slot in entry.get("slots", [])
                ],
            )
            for clause_type, entry in sorted(report.by_type.items())
        ],
    )


@router.get(
    "/runs/{rid}/market-snapshots",
    response_model=ListResponse[MarketSnapshotOut],
    tags=["runs"],
    responses={404: ERR},
)
async def list_market_snapshots(rid: UUID, db: Db) -> ListResponse[MarketSnapshotOut]:
    run = await _run(db, rid)
    # No `s3_key`: the raw answers are not downloadable (CLAUDE.md, security).
    rows = (
        await db.scalars(
            select(MarketSnapshot)
            .where(MarketSnapshot.run_id == run.id)
            .order_by(MarketSnapshot.indicator, MarketSnapshot.period_start, MarketSnapshot.id)
        )
    ).all()
    items = [
        MarketSnapshotOut(
            id=r.id,
            provider=r.provider,
            indicator=r.indicator,
            period_start=r.period_start,
            period_end=r.period_end,
            summary=r.summary,
            attribution=r.attribution,
            fetched_at=r.fetched_at,
        )
        for r in rows
    ]
    return ListResponse[MarketSnapshotOut](items=items, total=len(items))
