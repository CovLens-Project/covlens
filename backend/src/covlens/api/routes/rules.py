from uuid import UUID

from fastapi import Request

from covlens.api.errors import raise_not_implemented
from covlens.api.routes.projects import Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.rules import MappingOut, RuleVersionDetail, RuleVersionOut
from covlens.domain.types import RuleStatus

router = protected_router


@router.get(
    "/projects/{pid}/rules",
    response_model=ListResponse[RuleVersionOut],
    tags=["rules"],
    responses={501: ERR},
)
async def list_rules(
    pid: UUID,
    request: Request,
    status: RuleStatus | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[RuleVersionOut]:
    raise_not_implemented(request)


@router.get(
    "/rule-versions/{rvid}",
    response_model=RuleVersionDetail,
    tags=["rules"],
    responses={501: ERR},
)
async def get_rule_version(rvid: UUID, request: Request) -> RuleVersionDetail:
    raise_not_implemented(request)


@router.get(
    "/projects/{pid}/mappings",
    response_model=ListResponse[MappingOut],
    tags=["rules"],
    responses={501: ERR},
)
async def list_mappings(
    pid: UUID, request: Request, limit: Limit = 100, offset: Offset = 0
) -> ListResponse[MappingOut]:
    raise_not_implemented(request)
