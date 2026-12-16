from uuid import UUID

from fastapi import Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.review import (
    ChecklistItem,
    ChecklistPutRequest,
    ChecklistResponse,
    DecisionsRequest,
    DecisionsResponse,
    ReviewResponse,
)

router = protected_router


@router.get(
    "/runs/{rid}/checklist",
    response_model=ChecklistResponse,
    tags=["review"],
    responses={501: ERR},
)
async def get_checklist(rid: UUID, request: Request) -> ChecklistResponse:
    raise_not_implemented(request)


@router.put(
    "/runs/{rid}/checklist/{fid}",
    response_model=ChecklistItem,
    tags=["review"],
    responses={409: ERR, 501: ERR},
)
async def put_checklist_item(
    rid: UUID, fid: UUID, body: ChecklistPutRequest, request: Request
) -> ChecklistItem:
    raise_not_implemented(request)


@router.get(
    "/runs/{rid}/review", response_model=ReviewResponse, tags=["review"], responses={501: ERR}
)
async def get_review(rid: UUID, request: Request) -> ReviewResponse:
    raise_not_implemented(request)


@router.post(
    "/runs/{rid}/decisions",
    response_model=DecisionsResponse,
    status_code=202,
    tags=["review"],
    responses={409: ERR, 501: ERR},
)
async def submit_decisions(
    rid: UUID, body: DecisionsRequest, request: Request
) -> DecisionsResponse:
    raise_not_implemented(request)
