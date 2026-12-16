from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.errors import ApiError
from covlens.api.review_submit import validate_decisions
from covlens.api.review_view import (
    CHECKLIST_EVENT,
    checklist_items,
    current_input_set,
    review_requests,
    unchecked_count,
)
from covlens.api.routes.projects import Db
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.review import (
    ChecklistItem,
    ChecklistPutRequest,
    ChecklistResponse,
    DecisionsRequest,
    DecisionsResponse,
    ReviewResponse,
)
from covlens.api.security import require_role
from covlens.db.models import AuditEvent, ReviewDecision, ReviewRequest, Run
from covlens.db.models import ChecklistItem as ChecklistRow
from covlens.db.models.accounts import User
from covlens.db.models.runs import Job
from covlens.domain.types import DecisionAction, JobKind, ResumeRoute, Role, RunStatus
from covlens.graph.review_core import reviewer_actor, route_for
from covlens.graph.state import ResumePayload

RUN_NOT_FOUND = "RUN_NOT_FOUND"
FINDING_NOT_IN_CHECKLIST = "CHECKLIST_ITEM_NOT_FOUND"
INVALID_NOTE = "INVALID_NOTE"
RUN_NOT_WAITING_REVIEW = "RUN_NOT_WAITING_REVIEW"
CHECKLIST_LOCKED = "CHECKLIST_LOCKED"
REVIEW_SUBMITTED = "review_submitted"

router = protected_router
ReviewerUser = Annotated[User, Depends(require_role(Role.REVIEWER))]


async def _run(db: AsyncSession, rid: UUID, *, lock: bool = False) -> Run:
    query = select(Run).where(Run.id == rid)
    run = await db.scalar(query.with_for_update() if lock else query)
    if run is None:
        raise ApiError(404, RUN_NOT_FOUND, "Run not found")
    return run


def _require_waiting_review(run: Run) -> None:
    if run.status != RunStatus.WAITING_REVIEW.value:
        raise ApiError(
            409,
            RUN_NOT_WAITING_REVIEW,
            "Run is not waiting for review",
            {"status": run.status},
        )


@router.get(
    "/runs/{rid}/checklist",
    response_model=ChecklistResponse,
    tags=["review"],
    responses={404: ERR},
)
async def get_checklist(rid: UUID, db: Db) -> ChecklistResponse:
    run = await _run(db, rid)
    items = await checklist_items(db, run.id, await current_input_set(db, run, ChecklistRow))
    return ChecklistResponse(
        items=items,
        total=len(items),
        all_checked=all(i.status != "unchecked" for i in items),
    )


@router.put(
    "/runs/{rid}/checklist/{fid}",
    response_model=ChecklistItem,
    tags=["review"],
    responses={404: ERR, 409: ERR, 422: ERR},
)
async def put_checklist_item(
    rid: UUID, fid: UUID, body: ChecklistPutRequest, db: Db, user: ReviewerUser
) -> ChecklistItem:
    # Locked like decisions, so a check cannot slip in while a bundle is being submitted.
    run = await _run(db, rid, lock=True)
    _require_waiting_review(run)
    if not body.note.strip():
        raise ApiError(422, INVALID_NOTE, "A note is required for both agreed and disagreed")
    input_set_id = await current_input_set(db, run, ChecklistRow)
    row = await db.scalar(
        select(ChecklistRow).where(
            ChecklistRow.run_id == run.id,
            ChecklistRow.input_set_id == input_set_id,
            ChecklistRow.finding_id == fid,
        )
    )
    if row is None:
        raise ApiError(404, FINDING_NOT_IN_CHECKLIST, "Checklist item not found")
    row.status = body.status.value
    row.note = body.note
    row.checked_by = user.id
    # Ids and status only: the note body stays out of the audit data.
    db.add(
        AuditEvent(
            run_id=run.id,
            actor=reviewer_actor(user.id),
            event=CHECKLIST_EVENT,
            target=str(fid),
            data={"finding_id": str(fid), "status": body.status.value},
        )
    )
    await db.commit()
    (item,) = await checklist_items(db, run.id, input_set_id, fid)
    return item


@router.get(
    "/runs/{rid}/review",
    response_model=ReviewResponse,
    tags=["review"],
    responses={404: ERR},
)
async def get_review(rid: UUID, db: Db) -> ReviewResponse:
    run = await _run(db, rid)
    checklist_set = await current_input_set(db, run, ChecklistRow)
    return ReviewResponse(
        locked=await unchecked_count(db, run.id, checklist_set) > 0,
        requests=await review_requests(db, run, await current_input_set(db, run, ReviewRequest)),
    )


@router.post(
    "/runs/{rid}/decisions",
    response_model=DecisionsResponse,
    status_code=202,
    tags=["review"],
    responses={404: ERR, 409: ERR, 422: ERR},
)
async def submit_decisions(
    rid: UUID, body: DecisionsRequest, db: Db, user: ReviewerUser
) -> DecisionsResponse:
    run = await _run(db, rid, lock=True)
    _require_waiting_review(run)
    if await unchecked_count(db, run.id, await current_input_set(db, run, ChecklistRow)) > 0:
        raise ApiError(409, CHECKLIST_LOCKED, "Every checklist item must be checked first")
    request_set = await current_input_set(db, run, ReviewRequest)
    kinds = await validate_decisions(db, run.id, request_set, body.decisions)

    rows = [
        ReviewDecision(
            request_id=d.request_id,
            run_id=run.id,
            reviewer_id=user.id,
            action=d.action.value,
            reason=d.reason,
            payload=d.payload,
        )
        for d in body.decisions
    ]
    db.add_all(rows)
    await db.flush()
    route = route_for((d.action, k) for d, k in zip(body.decisions, kinds, strict=True))
    decision_ids = [r.id for r in rows]
    # A general supplement waits for material (03 §2.3); choosing a document version alone
    # also routes to `supplement` but has nothing to wait for, so it resumes at once.
    waits = route == ResumeRoute.SUPPLEMENT and any(
        d.action == DecisionAction.SUPPLEMENT for d in body.decisions
    )
    db.add(
        AuditEvent(
            run_id=run.id,
            actor=reviewer_actor(user.id),
            event=REVIEW_SUBMITTED,
            target=str(run.id),
            data={"route": route.value, "decision_ids": [str(i) for i in decision_ids]},
        )
    )
    if waits:
        run.status = RunStatus.WAITING_SUPPLEMENT.value
    else:
        payload = ResumePayload(route=route.value, decision_ids=decision_ids, reviewer_id=user.id)
        db.add(
            Job(
                kind=JobKind.RUN_RESUME.value,
                run_id=run.id,
                payload={"run_id": str(run.id), **payload.model_dump(mode="json")},
            )
        )
        run.status = RunStatus.QUEUED.value
    await db.commit()
    return DecisionsResponse(route=route, status=RunStatus(run.status))
