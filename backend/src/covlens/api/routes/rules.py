"""Rules and mappings read endpoints (05 §2.3)."""

from uuid import UUID

from sqlalchemy import select

from covlens.api.errors import ApiError
from covlens.api.routes.projects import PROJECT_NOT_FOUND, Db, Limit, Offset
from covlens.api.routes.system import ERR, protected_router
from covlens.api.rules_view import (
    count_rows,
    latest_mappings_query,
    latest_rules_query,
    mapping_items,
    rule_detail,
    rule_list_items,
)
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.rules import MappingOut, RuleVersionDetail, RuleVersionOut
from covlens.db.models.accounts import Project
from covlens.db.models.documents import CellMapping
from covlens.db.models.rules import RuleVersion
from covlens.domain.types import RuleStatus

router = protected_router

RULE_VERSION_NOT_FOUND = "RULE_VERSION_NOT_FOUND"


async def _require_project(db: Db, pid: UUID) -> None:
    if await db.scalar(select(Project.id).where(Project.id == pid)) is None:
        raise ApiError(404, PROJECT_NOT_FOUND, "Project not found")


@router.get(
    "/projects/{pid}/rules",
    response_model=ListResponse[RuleVersionOut],
    tags=["rules"],
    responses={404: ERR},
)
async def list_rules(
    pid: UUID,
    db: Db,
    status: RuleStatus | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ListResponse[RuleVersionOut]:
    await _require_project(db, pid)
    query = latest_rules_query(pid, status)
    total = await count_rows(db, query)
    rules = (
        await db.scalars(
            query.order_by(RuleVersion.slot_key, RuleVersion.id).limit(limit).offset(offset)
        )
    ).all()
    return ListResponse[RuleVersionOut](items=await rule_list_items(db, list(rules)), total=total)


@router.get(
    "/rule-versions/{rvid}",
    response_model=RuleVersionDetail,
    tags=["rules"],
    responses={404: ERR},
)
async def get_rule_version(rvid: UUID, db: Db) -> RuleVersionDetail:
    rule = await db.scalar(select(RuleVersion).where(RuleVersion.id == rvid))
    if rule is None:
        raise ApiError(404, RULE_VERSION_NOT_FOUND, "Rule version not found")
    return await rule_detail(db, rule)


@router.get(
    "/projects/{pid}/mappings",
    response_model=ListResponse[MappingOut],
    tags=["rules"],
    responses={404: ERR},
)
async def list_mappings(
    pid: UUID, db: Db, limit: Limit = 100, offset: Offset = 0
) -> ListResponse[MappingOut]:
    await _require_project(db, pid)
    query = latest_mappings_query(pid)
    total = await count_rows(db, query)
    mappings = (
        await db.scalars(
            query.order_by(CellMapping.metric, CellMapping.id).limit(limit).offset(offset)
        )
    ).all()
    return ListResponse[MappingOut](items=await mapping_items(db, list(mappings)), total=total)
