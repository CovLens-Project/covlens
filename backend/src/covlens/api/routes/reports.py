from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.errors import ApiError
from covlens.api.report_view import (
    api_issues,
    bundle_market,
    bundle_review_comment,
    draft_view,
    publication_detail,
    read_bundle,
)
from covlens.api.routes.projects import Db, Limit, Offset
from covlens.api.routes.review import RUN_NOT_FOUND
from covlens.api.routes.system import ERR, protected_router
from covlens.api.routes.uploads import Storage
from covlens.api.run_view import publisher_names, report_items, report_query
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.reports import (
    Publication,
    PublishRequest,
    PublishResponse,
    RejectRunRequest,
    RejectRunResponse,
    ReportDraft,
    ReportDraftPutRequest,
    ReportListItem,
)
from covlens.api.security import require_role
from covlens.db.models import AuditEvent, Run
from covlens.db.models.accounts import User
from covlens.db.models.review import Publication as PublicationRow
from covlens.db.models.review import ReportDraft as ReportDraftRow
from covlens.db.models.runs import Job
from covlens.domain.draft_checks import (
    DraftParagraphOut,
    DraftSections,
    DraftSentenceOut,
    to_validation,
)
from covlens.domain.types import JobKind, Role, RunStatus
from covlens.graph.draft_core import DraftBasis, issues_of, latest_draft, load_basis
from covlens.graph.review_core import reviewer_actor
from covlens.graph.state import FollowUpRequest, PublishRequestPayload, ResumePayload

PUBLICATION_NOT_FOUND = "PUBLICATION_NOT_FOUND"
REPORT_DRAFT_NOT_FOUND = "REPORT_DRAFT_NOT_FOUND"
RUN_NOT_WAITING_PUBLISH = "RUN_NOT_WAITING_PUBLISH"
DRAFT_HAS_ISSUES = "DRAFT_HAS_ISSUES"
RUN_NOT_CLOSABLE = "RUN_NOT_CLOSABLE"
REASON_REQUIRED = "REASON_REQUIRED"
# A run in these states waits for a person and can be ended without publishing (D-57).
CLOSABLE_STATUSES = frozenset({RunStatus.WAITING_PUBLISH.value, RunStatus.WAITING_SUPPLEMENT.value})

router = protected_router
ReviewerUser = Annotated[User, Depends(require_role(Role.REVIEWER))]


async def _run(db: AsyncSession, rid: UUID, *, lock: bool = False) -> Run:
    query = select(Run).where(Run.id == rid)
    run = await db.scalar(query.with_for_update() if lock else query)
    if run is None:
        raise ApiError(404, RUN_NOT_FOUND, "Run not found")
    return run


def _require_waiting_publish(run: Run) -> None:
    if run.status != RunStatus.WAITING_PUBLISH.value:
        raise ApiError(
            409,
            RUN_NOT_WAITING_PUBLISH,
            "Run is not waiting to be published",
            {"status": run.status},
        )


async def _newest_draft(db: AsyncSession, run: Run) -> ReportDraftRow:
    draft = await latest_draft(db, run.id, run.current_input_set_id)
    if draft is None:
        raise ApiError(404, REPORT_DRAFT_NOT_FOUND, "Report draft not found")
    return draft


async def _basis(db: AsyncSession, run: Run, input_set_id: UUID) -> DraftBasis:
    return await load_basis(
        db,
        run_id=run.id,
        input_set_id=input_set_id,
        reference_date=run.reference_date,
        period=(run.period_start, run.period_end),
    )


@router.get(
    "/runs/{rid}/report-draft",
    response_model=ReportDraft,
    tags=["reports"],
    responses={404: ERR},
)
async def get_report_draft(rid: UUID, db: Db) -> ReportDraft:
    run = await _run(db, rid)
    draft = await _newest_draft(db, run)
    return await draft_view(db, draft)


@router.put(
    "/runs/{rid}/report-draft",
    response_model=ReportDraft,
    tags=["reports"],
    responses={404: ERR, 409: ERR},
)
async def put_report_draft(
    rid: UUID, body: ReportDraftPutRequest, db: Db, user: ReviewerUser
) -> ReportDraft:
    run = await _run(db, rid, lock=True)
    _require_waiting_publish(run)
    previous = await _newest_draft(db, run)
    basis = await _basis(db, run, previous.input_set_id)
    paragraphs = [
        DraftParagraphOut(
            # A key that is not a finding of this round is a paragraph the person added.
            item_key=section.key if section.key in basis.items else None,
            sentences=[
                DraftSentenceOut(sentence=s.text, evidence_ids=list(s.evidence_ids))
                for s in section.sentences
            ],
        )
        for section in body.sections
    ]
    stored = DraftSections(
        basis_hash=DraftSections.model_validate(previous.sections).basis_hash,
        paragraphs=paragraphs,
    )
    # A person may save a draft with problems while editing; they block the publish, not the save.
    validation = to_validation(issues_of(stored, basis))
    newest = await db.scalar(
        select(func.max(ReportDraftRow.version)).where(ReportDraftRow.run_id == run.id)
    )
    draft = ReportDraftRow(
        run_id=run.id,
        input_set_id=previous.input_set_id,
        version=(newest or 0) + 1,
        sections=stored.model_dump(mode="json"),
        validation=validation.model_dump(mode="json"),
        edited_by=user.id,
    )
    db.add(draft)
    await db.flush()
    # Ids and counts only: the sentences stay out of the audit data.
    db.add(
        AuditEvent(
            run_id=run.id,
            actor=reviewer_actor(user.id),
            event="report_draft_edited",
            target=str(draft.id),
            data={
                "draft_id": str(draft.id),
                "version": draft.version,
                "issues": len(validation.issues),
            },
        )
    )
    await db.commit()
    return await draft_view(db, draft)


@router.post(
    "/runs/{rid}:publish",
    response_model=PublishResponse,
    status_code=202,
    tags=["reports"],
    responses={404: ERR, 409: ERR},
)
async def publish_run(
    rid: UUID, body: PublishRequest, db: Db, user: ReviewerUser
) -> PublishResponse:
    run = await _run(db, rid, lock=True)
    _require_waiting_publish(run)
    draft = await _newest_draft(db, run)
    stored = DraftSections.model_validate(draft.sections)
    # The saved validation is not trusted: the sentences are checked again (03 §4.8).
    issues = issues_of(stored, await _basis(db, run, draft.input_set_id))
    if issues:
        raise ApiError(
            409,
            DRAFT_HAS_ISSUES,
            "The draft has problems that must be fixed before publishing",
            {"issues": [i.model_dump(mode="json") for i in api_issues(stored, issues)]},
        )
    payload = ResumePayload(
        route="publish",
        decision_ids=[],
        reviewer_id=user.id,
        publish_request=PublishRequestPayload(
            comment=body.comment,
            follow_ups=[FollowUpRequest.model_validate(f.model_dump()) for f in body.follow_ups],
        ),
    )
    db.add(
        Job(
            kind=JobKind.RUN_RESUME.value,
            run_id=run.id,
            payload={"run_id": str(run.id), **payload.model_dump(mode="json")},
        )
    )
    run.status = RunStatus.QUEUED.value
    # The note's text stays out of the audit data; the bundle holds it.
    db.add(
        AuditEvent(
            run_id=run.id,
            actor=reviewer_actor(user.id),
            event="publish_requested",
            target=str(draft.id),
            data={"draft_id": str(draft.id), "follow_ups": len(body.follow_ups)},
        )
    )
    await db.commit()
    return PublishResponse(status=RunStatus(run.status))


@router.post(
    "/runs/{rid}:reject",
    response_model=RejectRunResponse,
    tags=["reports"],
    responses={404: ERR, 409: ERR, 422: ERR},
)
async def reject_run(
    rid: UUID, body: RejectRunRequest, db: Db, user: ReviewerUser
) -> RejectRunResponse:
    reason = body.reason.strip()
    if not reason:
        raise ApiError(422, REASON_REQUIRED, "A reason is required to end a run")
    run = await _run(db, rid, lock=True)
    if run.status not in CLOSABLE_STATUSES:
        raise ApiError(
            409,
            RUN_NOT_CLOSABLE,
            "Only a run waiting to publish or for a supplement can be ended",
            {"status": run.status},
        )
    # The graph is not resumed and the checkpoint stays: the run simply stops (D-57).
    previous = run.status
    run.status = RunStatus.REJECTED.value
    db.add(
        AuditEvent(
            run_id=run.id,
            actor=reviewer_actor(user.id),
            event="run_rejected",
            target=str(run.id),
            data={"from_status": previous, "reason": reason},
        )
    )
    await db.commit()
    return RejectRunResponse(status=RunStatus(run.status))


@router.get(
    "/reports",
    response_model=ListResponse[ReportListItem],
    tags=["reports"],
)
async def list_reports(
    db: Db,
    project_id: UUID | None = None,
    published: bool | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[ReportListItem]:
    query, draft, _ = report_query(project_id, published)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await db.execute(
            query.order_by(
                func.coalesce(
                    func.greatest(draft.c.created_at, query.selected_columns.published_at),
                    query.selected_columns.run_created_at,
                ).desc(),
                query.selected_columns.id,
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ListResponse[ReportListItem](
        items=report_items(list(rows), await publisher_names(db, list(rows))), total=total
    )


@router.get(
    "/publications/{pubid}",
    response_model=Publication,
    tags=["reports"],
    responses={404: ERR},
)
async def get_publication(pubid: UUID, db: Db, storage: Storage) -> Publication:
    row = await db.scalar(select(PublicationRow).where(PublicationRow.id == pubid))
    bundle = await read_bundle(storage, row.s3_key) if row is not None else {}
    detail = (
        await publication_detail(db, row, bundle_review_comment(bundle), bundle_market(bundle))
        if row is not None
        else None
    )
    if detail is None:
        raise ApiError(404, PUBLICATION_NOT_FOUND, "Publication not found")
    return detail
