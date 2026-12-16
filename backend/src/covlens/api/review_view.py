"""Read side of the review screens: checklist and decision requests (05 §2.5)."""

from collections import defaultdict
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.run_view import finding_rows_from, finding_select
from covlens.api.schemas.common import Evidence
from covlens.api.schemas.review import (
    ChecklistItem as ChecklistItemOut,
)
from covlens.api.schemas.review import (
    ReviewOption,
    ReviewRequestOut,
)
from covlens.db.models import (
    AuditEvent,
    CalcRecord,
    CellMapping,
    ChecklistItem,
    Document,
    Finding,
    InterpretationResult,
    Project,
    ReviewRequest,
    RuleVersion,
    Run,
)
from covlens.domain.config import load_clause_types, load_project
from covlens.domain.types import ChecklistStatus, ReviewRequestKind
from covlens.graph.nodes.compare import _clause_evidence

CHECKLIST_EVENT = "checklist_checked"
_EVIDENCE = TypeAdapter(list[Evidence])


async def current_input_set(db: AsyncSession, run: Run, model: Any) -> UUID | None:
    """The run's current round, or the newest round that has rows of `model` (05 §2.5)."""
    if run.current_input_set_id is not None:
        return run.current_input_set_id
    found = await db.scalar(
        select(model.input_set_id)
        .where(model.run_id == run.id)
        .order_by(model.created_at.desc(), model.id.desc())
        .limit(1)
    )
    return found if isinstance(found, UUID) else None


async def unchecked_count(db: AsyncSession, run_id: UUID, input_set_id: UUID | None) -> int:
    if input_set_id is None:
        return 0
    return (
        await db.scalar(
            select(func.count())
            .select_from(ChecklistItem)
            .where(
                ChecklistItem.run_id == run_id,
                ChecklistItem.input_set_id == input_set_id,
                ChecklistItem.status == ChecklistStatus.UNCHECKED.value,
            )
        )
        or 0
    )


async def checklist_items(
    db: AsyncSession, run_id: UUID, input_set_id: UUID | None, finding_id: UUID | None = None
) -> list[ChecklistItemOut]:
    if input_set_id is None:
        return []
    where = [ChecklistItem.run_id == run_id, ChecklistItem.input_set_id == input_set_id]
    if finding_id is not None:
        where.append(ChecklistItem.finding_id == finding_id)
    # One join for titles: never a query per finding.
    rows = (
        await db.execute(
            finding_select()
            .add_columns(ChecklistItem)
            .join(ChecklistItem, ChecklistItem.finding_id == Finding.id)
            .where(*where)
            .order_by(Finding.stage, Finding.item_key, Finding.id)
        )
    ).all()
    summaries = finding_rows_from([tuple(r[:4]) for r in rows])
    checked_at = {
        t: at
        for t, at in (
            await db.execute(
                select(AuditEvent.target, func.max(AuditEvent.at))
                .where(AuditEvent.run_id == run_id, AuditEvent.event == CHECKLIST_EVENT)
                .group_by(AuditEvent.target)
            )
        ).all()
    }
    items = []
    for summary, row in zip(summaries, rows, strict=True):
        item: ChecklistItem = row[4]
        unchecked = item.status == ChecklistStatus.UNCHECKED.value
        items.append(
            ChecklistItemOut(
                finding_id=item.finding_id,
                item_key=summary.item_key,
                title=summary.title,
                status=ChecklistStatus(item.status),
                note=None if unchecked or not item.note else item.note,
                checked_by=item.checked_by,
                # No column for it (04 §2.6): the audit event of the last check carries the time.
                checked_at=None if unchecked else checked_at.get(str(item.finding_id)),
            )
        )
    return items


def _slot_title(config_key: str, slot_key: str | None) -> str | None:
    if slot_key is None:
        return None
    config = load_project(config_key)
    slot = next((s for s in config.slots if s.slot_key == slot_key), None)
    if slot is None:
        return slot_key
    names = {t.key: t.name_ko for t in load_clause_types().types}
    return names.get(slot.clause_type, slot.clause_type)


def _metric_title(config_key: str, metric: str) -> str:
    config = load_project(config_key)
    return next((m.name_ko for m in config.metrics if m.key == metric), metric)


async def _interpretation_previews(
    db: AsyncSession, run_id: UUID, input_set_id: UUID, rule_ids: set[UUID]
) -> dict[UUID, dict[str, list[dict[str, object]]]]:
    """rule id -> reading label -> per-item results (D-38). Numbers come from calc records."""
    if not rule_ids:
        return {}
    rows = (
        await db.execute(
            select(Finding.rule_version_id, Finding.item_key, InterpretationResult, CalcRecord)
            .join(InterpretationResult, InterpretationResult.finding_id == Finding.id)
            .outerjoin(CalcRecord, CalcRecord.id == InterpretationResult.calc_record_id)
            .where(
                Finding.run_id == run_id,
                Finding.input_set_id == input_set_id,
                Finding.rule_version_id.in_(rule_ids),
            )
            .order_by(Finding.item_key, InterpretationResult.label)
        )
    ).all()
    out: dict[UUID, dict[str, list[dict[str, object]]]] = defaultdict(lambda: defaultdict(list))
    for rule_id, item_key, result, calc in rows:
        if rule_id is None:
            continue
        out[rule_id][result.label].append(
            {
                "item_key": item_key,
                "verdict": result.verdict,
                "result": calc.result if calc is not None else None,
            }
        )
    return out


def _options(
    request: ReviewRequest, previews: dict[str, list[dict[str, object]]]
) -> list[ReviewOption]:
    out = []
    for index, raw in enumerate(request.options or []):
        preview: dict[str, object] | None = dict(raw["preview"]) if raw.get("preview") else None
        if request.kind == ReviewRequestKind.INTERPRETATION.value:
            results = previews.get(str(raw.get("label")), previews.get(chr(ord("A") + index)))
            if results:
                preview = {**(preview or {}), "results": results}
        out.append(ReviewOption(value=str(raw["value"]), label=str(raw["label"]), preview=preview))
    return out


async def review_requests(
    db: AsyncSession, run: Run, input_set_id: UUID | None
) -> list[ReviewRequestOut]:
    if input_set_id is None:
        return []
    requests = list(
        await db.scalars(
            select(ReviewRequest)
            .where(ReviewRequest.run_id == run.id, ReviewRequest.input_set_id == input_set_id)
            .order_by(ReviewRequest.created_at, ReviewRequest.id)
        )
    )
    if not requests:
        return []
    config_key = await db.scalar(select(Project.config_key).where(Project.id == run.project_id))
    if config_key is None:
        raise LookupError(f"run {run.id} has no project")
    targets = {r.target_id for r in requests if r.target_id is not None}
    rules = {
        r.id: r for r in await db.scalars(select(RuleVersion).where(RuleVersion.id.in_(targets)))
    }
    mappings = {
        m.id: m for m in await db.scalars(select(CellMapping).where(CellMapping.id.in_(targets)))
    }
    documents = {
        d.id: d.title for d in await db.scalars(select(Document).where(Document.id.in_(targets)))
    }
    previews = await _interpretation_previews(
        db,
        run.id,
        input_set_id,
        {
            r.target_id
            for r in requests
            if r.kind == ReviewRequestKind.INTERPRETATION.value and r.target_id is not None
        },
    )

    out = []
    for request in requests:
        impact: dict[str, Any] = dict(request.impact or {})
        rule = rules.get(request.target_id) if request.target_id else None
        mapping = mappings.get(request.target_id) if request.target_id else None
        kind = ReviewRequestKind(request.kind)
        # Codes or source names only; the screen puts Korean on them (CLAUDE.md).
        if kind == ReviewRequestKind.MAPPING:
            title = _metric_title(config_key, mapping.metric) if mapping else "mapping"
        elif kind == ReviewRequestKind.VERSION_CONFLICT:
            title = documents.get(request.target_id, "document") if request.target_id else ""
        elif kind == ReviewRequestKind.MISSING_TYPE:
            clause_type = str(impact.get("clause_type", ""))
            title = next(
                (t.name_ko for t in load_clause_types().types if t.key == clause_type), clause_type
            )
        else:
            slot_key = rule.slot_key if rule else impact.get("slot_key")
            title = _slot_title(config_key, str(slot_key) if slot_key else None) or ""
        evidence_ids = [str(e) for e in impact.get("evidence_ids") or []] or (
            list(rule.evidence_ids) if rule else []
        )
        evidence = (
            _EVIDENCE.validate_python(await _clause_evidence(db, evidence_ids))
            if kind in (ReviewRequestKind.RULE, ReviewRequestKind.INTERPRETATION)
            else []
        )
        out.append(
            ReviewRequestOut(
                id=request.id,
                kind=kind,
                target_id=str(request.target_id) if request.target_id else "",
                title=title,
                why=request.why,
                options=_options(
                    request, previews.get(request.target_id, {}) if request.target_id else {}
                ),
                impact=impact,
                evidence=evidence,
                status=request.status,
            )
        )
    return out
