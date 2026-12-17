"""Rules and mappings read endpoints (05 §2.3)."""

import re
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
    mapping_used_by,
    rule_detail,
    rule_list_items,
)
from covlens.api.schemas.common import ListResponse
from covlens.api.schemas.rules import (
    ApprovalRecord,
    FormulaRef,
    MappingDetail,
    MappingOut,
    RuleVersionDetail,
    RuleVersionOut,
)
from covlens.db.models.accounts import Project
from covlens.db.models.documents import CellMapping, DocumentVersion, ModelCell
from covlens.db.models.rules import Approval, RuleVersion
from covlens.domain.types import MappingStatus, RuleStatus

MAPPING_NOT_FOUND = "MAPPING_NOT_FOUND"
# `Sheet!A1`, `'My Sheet'!$B$3`, or a bare `A1` (same sheet). Ranges yield both end cells.
_REF = re.compile(
    r"(?<![A-Za-z0-9_.])(?:(?:'(?P<q>[^']+)'|(?P<s>[A-Za-z_][\w.]*))!)?\$?(?P<c>[A-Z]{1,3})\$?(?P<r>[0-9]+)(?![A-Za-z0-9_(])"
)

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


def _formula_cells(formula: str, home_sheet: str) -> list[tuple[str, str]]:
    seen: dict[tuple[str, str], None] = {}
    for m in _REF.finditer(formula):
        sheet = m.group("q") or m.group("s") or home_sheet
        seen[(sheet, f"{m.group('c')}{m.group('r')}")] = None
    return list(seen)


@router.get(
    "/mappings/{mid}",
    response_model=MappingDetail,
    tags=["rules"],
    responses={404: ERR},
)
async def get_mapping(mid: UUID, db: Db) -> MappingDetail:
    row = (
        await db.execute(
            select(CellMapping, ModelCell, DocumentVersion.is_mock)
            .join(ModelCell, ModelCell.id == CellMapping.model_cell_id)
            .join(DocumentVersion, DocumentVersion.id == ModelCell.document_version_id)
            .where(CellMapping.id == mid)
        )
    ).first()
    if row is None:
        raise ApiError(404, MAPPING_NOT_FOUND, "Mapping not found")
    mapping, cell, is_mock = row

    refs: list[FormulaRef] = []
    if cell.formula:
        wanted = _formula_cells(cell.formula, cell.sheet)
        found = {
            (c.sheet, c.cell): c
            for c in await db.scalars(
                select(ModelCell).where(
                    ModelCell.document_version_id == cell.document_version_id,
                    ModelCell.sheet.in_({s for s, _ in wanted}),
                    ModelCell.cell.in_({c for _, c in wanted}),
                )
            )
        }
        for sheet, address in wanted:
            hit = found.get((sheet, address))
            refs.append(
                FormulaRef(
                    sheet=sheet,
                    cell=address,
                    row_label=hit.row_label if hit else None,
                    value=(hit.value_num if hit.value_num is not None else hit.value_text)
                    if hit
                    else None,
                    unit=hit.unit if hit else None,
                    resolved=hit is not None,
                )
            )

    approvals = (
        await db.scalars(
            select(Approval)
            .where(Approval.target_kind == "mapping", Approval.target_id == mapping.id)
            .order_by(Approval.approved_at, Approval.id)
        )
    ).all()
    (own,) = await mapping_items(db, [mapping])
    return MappingDetail(
        id=mapping.id,
        project_id=mapping.project_id,
        metric=mapping.metric,
        sheet=cell.sheet,
        cell=cell.cell,
        status=MappingStatus(mapping.status),
        definition_note=mapping.definition_note,
        is_mock=is_mock,
        document_version_id=cell.document_version_id,
        row_label=cell.row_label,
        value=own.value,
        unit=own.unit,
        consistency=own.consistency,
        consistency_run_id=own.consistency_run_id,
        formula=cell.formula,
        formula_refs=refs,
        used_by=await mapping_used_by(db, mapping.project_id, mapping.metric),
        approvals=[
            ApprovalRecord(
                approved_by=a.approved_by,
                run_id=a.run_id,
                approved_at=a.approved_at,
                revoked_reason=a.revoked_reason,
            )
            for a in approvals
        ],
    )
