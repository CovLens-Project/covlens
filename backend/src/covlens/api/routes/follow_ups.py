from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.projects import Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.follow_ups import FollowUpDetail, FollowUpPatch, FollowUpRow
from covlens.api.security import require_role
from covlens.db.models.accounts import User
from covlens.domain.types import FollowUpStatus, Role

router = protected_router
ReviewerUser = Annotated[User, Depends(require_role(Role.REVIEWER))]


@router.get(
    "/follow-ups",
    response_model=ListResponse[FollowUpRow],
    tags=["follow-ups"],
    responses={501: ERR},
)
async def list_follow_ups(
    request: Request,
    status: FollowUpStatus | None = None,
    overdue: bool | None = None,
    project_id: UUID | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[FollowUpRow]:
    raise_not_implemented(request)


@router.get(
    "/follow-ups/{fuid}",
    response_model=FollowUpDetail,
    tags=["follow-ups"],
    responses={404: ERR, 501: ERR},
)
async def get_follow_up(fuid: UUID, request: Request) -> FollowUpDetail:
    raise_not_implemented(request)


@router.patch(
    "/follow-ups/{fuid}",
    response_model=FollowUpDetail,
    tags=["follow-ups"],
    responses={404: ERR, 501: ERR},
)
async def patch_follow_up(
    fuid: UUID, body: FollowUpPatch, request: Request, user: ReviewerUser
) -> FollowUpDetail:
    raise_not_implemented(request)
