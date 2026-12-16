from typing import Annotated
from uuid import UUID

from fastapi import Depends

from covlens.api.errors import ApiError
from covlens.api.follow_up_view import apply_patch, follow_up_detail
from covlens.api.follow_up_view import list_follow_ups as _list
from covlens.api.routes.projects import Db, Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.follow_ups import FollowUpDetail, FollowUpPatch, FollowUpRow
from covlens.api.security import require_role
from covlens.db.models.accounts import User
from covlens.db.models.review import FollowUp
from covlens.domain.types import FollowUpStatus, Role

router = protected_router
ReviewerUser = Annotated[User, Depends(require_role(Role.REVIEWER))]
FOLLOW_UP_NOT_FOUND = "FOLLOW_UP_NOT_FOUND"


@router.get(
    "/follow-ups",
    response_model=ListResponse[FollowUpRow],
    tags=["follow-ups"],
    responses={422: ERR},
)
async def list_follow_ups(
    db: Db,
    status: FollowUpStatus | None = None,
    overdue: bool | None = None,
    project_id: UUID | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[FollowUpRow]:
    items, total = await _list(
        db, status=status, overdue=overdue, project_id=project_id, limit=limit, offset=offset
    )
    return ListResponse[FollowUpRow](items=items, total=total)


@router.get(
    "/follow-ups/{fuid}",
    response_model=FollowUpDetail,
    tags=["follow-ups"],
    responses={404: ERR},
)
async def get_follow_up(fuid: UUID, db: Db) -> FollowUpDetail:
    detail = await follow_up_detail(db, fuid)
    if detail is None:
        raise ApiError(404, FOLLOW_UP_NOT_FOUND, "Follow-up not found")
    return detail


@router.patch(
    "/follow-ups/{fuid}",
    response_model=FollowUpDetail,
    tags=["follow-ups"],
    responses={404: ERR, 422: ERR},
)
async def patch_follow_up(
    fuid: UUID, body: FollowUpPatch, db: Db, user: ReviewerUser
) -> FollowUpDetail:
    # Locked so two reviewers editing at once cannot drop each other's log lines.
    fu = await db.get(FollowUp, fuid, with_for_update=True)
    if fu is None:
        raise ApiError(404, FOLLOW_UP_NOT_FOUND, "Follow-up not found")
    await apply_patch(db, fu, body, user)
    await db.commit()
    detail = await follow_up_detail(db, fuid)
    if detail is None:
        raise ApiError(404, FOLLOW_UP_NOT_FOUND, "Follow-up not found")
    return detail
