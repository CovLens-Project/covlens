"""Read side of rules, mappings and clauses (05 §2.3, §2.2; F-06)."""

from collections import defaultdict
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.schemas.common import Evidence
from covlens.api.schemas.documents import ClauseOut, ClauseRefOut, Translation
from covlens.api.schemas.findings import Consistency
from covlens.api.schemas.rules import (
    ApprovalRecord,
    MappingOut,
    MappingRuleUse,
    RuleBasisLabel,
    RuleInterpretation,
    RuleVersionDetail,
    RuleVersionOut,
)
from covlens.db.models.accounts import User
from covlens.db.models.documents import (
    CellMapping,
    Clause,
    ClauseLabel,
    ClauseRef,
    ClauseTranslation,
    DocumentVersion,
    ModelCell,
)
from covlens.db.models.findings import Finding
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import Run
from covlens.domain.types import RuleStatus, TranslationStatus
from covlens.graph.model_rules import AUTHOR_PREFIX as MODEL_RULE_AUTHOR_PREFIX
from covlens.graph.nodes.compare import _clause_evidence
from covlens.tools.search import InvalidEvidenceIdError, parse_evidence_id

_EVIDENCE: TypeAdapter[list[Evidence]] = TypeAdapter(list[Evidence])
TRANSLATION_LANG = "ko"


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# --- rules -------------------------------------------------------------------------------------


def latest_rules_query(project_id: UUID, status: RuleStatus | None) -> Select[RuleVersion]:
    """Newest version per slot (05 §2.3), then the status filter on that newest version."""
    newest = (
        select(RuleVersion.id)
        .where(RuleVersion.project_id == project_id)
        .ext(distinct_on(RuleVersion.slot_key))
        .order_by(RuleVersion.slot_key, RuleVersion.created_at.desc(), RuleVersion.id.desc())
        .subquery()
    )
    query = select(RuleVersion).where(RuleVersion.id.in_(select(newest.c.id)))
    if status is not None:
        query = query.where(RuleVersion.status == status.value)
    return query


async def count_rows(db: AsyncSession, query: Select[Any]) -> int:
    return await db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0


async def approvals_of(
    db: AsyncSession, kind: str, ids: list[UUID]
) -> dict[UUID, list[ApprovalRecord]]:
    out: dict[UUID, list[ApprovalRecord]] = defaultdict(list)
    if not ids:
        return out
    rows = await db.execute(
        select(Approval, User.display_name)
        .outerjoin(User, User.id == Approval.approved_by)
        .where(Approval.target_kind == kind, Approval.target_id.in_(ids))
        .order_by(Approval.approved_at, Approval.id)
    )
    for a, name in rows.tuples():
        out[a.target_id].append(
            ApprovalRecord(
                approved_by=a.approved_by,
                approved_by_name=name,
                run_id=a.run_id,
                approved_at=a.approved_at,
                revoked_reason=a.revoked_reason,
            )
        )
    return out


async def _mock_rules(db: AsyncSession, rules: list[RuleVersion]) -> set[UUID]:
    """A rule is mock when any document version it cites is (the flag is data, D-32)."""
    version_of: dict[UUID, set[UUID]] = {}
    for rule in rules:
        found: set[UUID] = set()
        for evidence_id in rule.evidence_ids:
            try:
                found.add(parse_evidence_id(evidence_id)[0])
            except InvalidEvidenceIdError:
                continue
        version_of[rule.id] = found
    wanted = set().union(*version_of.values()) if version_of else set()
    if not wanted:
        return set()
    mock_versions = set(
        (
            await db.scalars(
                select(DocumentVersion.id).where(
                    DocumentVersion.id.in_(wanted), DocumentVersion.is_mock.is_(True)
                )
            )
        ).all()
    )
    return {rid for rid, versions in version_of.items() if versions & mock_versions}


def _as_dict(value: Any, key: str = "value") -> dict[str, object]:
    return value if isinstance(value, dict) else {key: value}


def _rule_fields(
    rule: RuleVersion, approvals: list[ApprovalRecord], is_mock: bool
) -> dict[str, Any]:
    return {
        "id": rule.id,
        "project_id": rule.project_id,
        "slot_key": rule.slot_key,
        "metric": rule.metric,
        "comparator": rule.comparator,
        "threshold": _as_dict(rule.threshold),
        "period": rule.period,
        "deductions": [d for d in (rule.deductions or []) if isinstance(d, dict)],
        "consequence": rule.consequence,
        "formula_id": rule.formula_id,
        "status": RuleStatus(rule.status),
        "author": rule.author,
        "quote": rule.quote,
        "approvals": approvals,
        "is_mock": is_mock,
    }


def source_mapping(author: str) -> UUID | None:
    """The cell mapping a model assumption rule was made from, else None (D-43 (2))."""
    if not author.startswith(MODEL_RULE_AUTHOR_PREFIX):
        return None
    try:
        return UUID(author.removeprefix(MODEL_RULE_AUTHOR_PREFIX))
    except ValueError:
        return None


async def _rule_approvals(
    db: AsyncSession, rules: list[RuleVersion]
) -> dict[UUID, list[ApprovalRecord]]:
    """A model assumption rule gets no review request of its own: approving its mapping is its
    approval (`graph.model_rules`), so the mapping's records are shown as the rule's."""
    out = await approvals_of(db, "rule", [r.id for r in rules])
    via = {r.id: m for r in rules if (m := source_mapping(r.author)) is not None}
    if via:
        by_mapping = await approvals_of(db, "mapping", list(set(via.values())))
        for rule_id, mapping_id in via.items():
            out[rule_id] = [*out[rule_id], *by_mapping[mapping_id]]
    return out


async def rule_list_items(db: AsyncSession, rules: list[RuleVersion]) -> list[RuleVersionOut]:
    approvals = await _rule_approvals(db, rules)
    mock = await _mock_rules(db, rules)
    return [RuleVersionOut(**_rule_fields(r, approvals[r.id], r.id in mock)) for r in rules]


async def rule_detail(db: AsyncSession, rule: RuleVersion) -> RuleVersionDetail:
    approvals = await _rule_approvals(db, [rule])
    mock = await _mock_rules(db, [rule])
    evidence = _EVIDENCE.validate_python(await _clause_evidence(db, list(rule.evidence_ids)))
    interpretations = (
        [RuleInterpretation.model_validate(i) for i in rule.interpretations]
        if rule.interpretations
        else None
    )
    return RuleVersionDetail(
        **_rule_fields(rule, approvals[rule.id], rule.id in mock),
        input_refs=[str(r) for r in (rule.input_refs or [])],
        evidence=evidence,
        interpretations=interpretations,
        supersedes_id=rule.supersedes_id,
    )


# --- mappings ----------------------------------------------------------------------------------


def latest_mappings_query(project_id: UUID) -> Select[CellMapping]:
    """Newest mapping per metric, the same rule the asset card counts by (project_view)."""
    newest = (
        select(CellMapping.id)
        .where(CellMapping.project_id == project_id)
        .ext(distinct_on(CellMapping.metric))
        .order_by(CellMapping.metric, CellMapping.created_at.desc(), CellMapping.id.desc())
        .subquery()
    )
    return select(CellMapping).where(CellMapping.id.in_(select(newest.c.id)))


async def _stored_consistency(
    db: AsyncSession, mappings: list[CellMapping]
) -> dict[tuple[UUID, str], tuple[Consistency, UUID]]:
    """Newest stored consistency per (project, metric): a finding's own record, not recomputed.

    Only the current round of each run counts, and the newest run wins (04 §2.5).
    """
    rows = (
        await db.execute(
            select(Run.project_id, RuleVersion.metric, Finding.consistency, Run.id)
            .select_from(Finding)
            .join(
                Run, (Run.id == Finding.run_id) & (Run.current_input_set_id == Finding.input_set_id)
            )
            .join(RuleVersion, RuleVersion.id == Finding.rule_version_id)
            .where(
                Run.project_id.in_({m.project_id for m in mappings}),
                RuleVersion.metric.in_({m.metric for m in mappings}),
                Finding.consistency.is_not(None),
            )
            .order_by(Run.created_at, Run.id, Finding.item_key)
        )
    ).all()
    # Ascending order: a later row overwrites an earlier one, so the newest run is kept.
    # A JSON null passes `is_not(None)` (only SQL NULL is filtered), so skip it here.
    return {
        (pid, metric): (Consistency.model_validate(c), rid)
        for pid, metric, c, rid in rows
        if c is not None
    }


async def mapping_items(db: AsyncSession, mappings: list[CellMapping]) -> list[MappingOut]:
    if not mappings:
        return []
    cells = {
        c.id: (c, mock)
        for c, mock in (
            await db.execute(
                select(ModelCell, DocumentVersion.is_mock)
                .join(DocumentVersion, DocumentVersion.id == ModelCell.document_version_id)
                .where(ModelCell.id.in_([m.model_cell_id for m in mappings]))
            )
        ).all()
    }
    stored = await _stored_consistency(db, mappings)
    return [
        MappingOut(
            id=m.id,
            project_id=m.project_id,
            metric=m.metric,
            sheet=cells[m.model_cell_id][0].sheet,
            cell=cells[m.model_cell_id][0].cell,
            status=m.status,
            definition_note=m.definition_note,
            is_mock=cells[m.model_cell_id][1],
            value=_cell_value(cells[m.model_cell_id][0]),
            unit=cells[m.model_cell_id][0].unit,
            consistency=stored[(m.project_id, m.metric)][0]
            if (m.project_id, m.metric) in stored
            else None,
            consistency_run_id=stored[(m.project_id, m.metric)][1]
            if (m.project_id, m.metric) in stored
            else None,
        )
        for m in mappings
    ]


def _cell_value(cell: ModelCell) -> Decimal | str | None:
    return cell.value_num if cell.value_num is not None else cell.value_text


async def mapping_used_by(db: AsyncSession, project_id: UUID, metric: str) -> list[MappingRuleUse]:
    """Newest version per slot (same basis as the rule list) that reads `metric`.

    Rules without a formula read no mapping value (D-54), so they are not uses of it.
    """
    rules = [
        rule
        for rule in (
            await db.scalars(latest_rules_query(project_id, None).order_by(RuleVersion.slot_key))
        ).all()
        if rule.formula_id
        and (rule.metric == metric or metric in [str(r) for r in (rule.input_refs or [])])
    ]
    approvals = await _rule_approvals(db, rules)
    uses: list[MappingRuleUse] = []
    for rule in rules:
        basis = [
            RuleBasisLabel(
                evidence_id=e["evidence_id"],
                document_title=e["document_title"],
                clause_no=e["clause_no"],
            )
            for e in await _clause_evidence(db, list(rule.evidence_ids))
        ]
        uses.append(
            MappingRuleUse(
                rule_version_id=rule.id,
                slot_key=rule.slot_key,
                status=RuleStatus(rule.status),
                metric=rule.metric,
                comparator=rule.comparator,
                threshold=rule.threshold,
                formula_id=rule.formula_id,
                run_id=rule.run_id,
                basis=basis,
                approvals=approvals[rule.id],
            )
        )
    return uses


# --- clauses -----------------------------------------------------------------------------------


def clauses_query(version_id: UUID, q: str | None, page: int | None) -> Select[Clause]:
    query = select(Clause).where(Clause.document_version_id == version_id)
    if q:
        pattern = f"%{escape_like(q)}%"
        query = query.where(
            Clause.clause_no.ilike(pattern, escape="\\")
            | Clause.text.ilike(pattern, escape="\\")
            | Clause.heading.ilike(pattern, escape="\\")
        )
    if page is not None:
        # Clauses without page data cannot be placed on a page, so they never match.
        query = query.where(
            Clause.page_from.is_not(None),
            Clause.page_from <= page,
            func.coalesce(Clause.page_to, Clause.page_from) >= page,
        )
    return query


def _translation(rows: list[ClauseTranslation]) -> Translation:
    if not rows:
        return Translation(status=TranslationStatus.PENDING)
    # A finished translation wins over a newer failed one from another prompt version.
    best = sorted(rows, key=lambda t: (t.status == TranslationStatus.DONE.value, t.created_at))[-1]
    notes = [str(n) for n in (best.check_notes or [])]
    return Translation(status=TranslationStatus(best.status), text_ko=best.text, check_notes=notes)


async def clause_items(
    db: AsyncSession, version_id: UUID, clauses: list[Clause]
) -> list[ClauseOut]:
    if not clauses:
        return []
    ids = [c.id for c in clauses]
    labels: dict[UUID, list[str]] = defaultdict(list)
    for cid, label in await db.execute(
        select(ClauseLabel.clause_id, ClauseLabel.label)
        .where(ClauseLabel.clause_id.in_(ids))
        .order_by(ClauseLabel.label)
    ):
        labels[cid].append(label)
    refs: dict[UUID, list[ClauseRefOut]] = defaultdict(list)
    for r in await db.scalars(
        select(ClauseRef)
        .where(ClauseRef.from_clause_id.in_(ids))
        .order_by(ClauseRef.to_clause_no, ClauseRef.id)
    ):
        refs[r.from_clause_id].append(
            ClauseRefOut(
                to_clause_no=r.to_clause_no,
                kind=r.kind,
                broken=r.broken,
                mismatch=r.mismatch,
                suggested_target=r.suggested_target,
                check_note=r.check_note,
            )
        )
    translations: dict[str, list[ClauseTranslation]] = defaultdict(list)
    for t in await db.scalars(
        select(ClauseTranslation).where(
            ClauseTranslation.text_hash.in_({c.text_hash for c in clauses}),
            ClauseTranslation.target_lang == TRANSLATION_LANG,
        )
    ):
        translations[t.text_hash].append(t)
    return [
        ClauseOut(
            id=c.id,
            evidence_id=f"clause:{version_id}:{c.clause_no}",
            clause_no=c.clause_no,
            heading=c.heading,
            excerpt=c.text,
            language=c.language,
            page_from=c.page_from,
            page_to=c.page_to,
            labels=labels[c.id],
            refs=refs[c.id],
            needs_source_check=c.needs_source_check,
            translation=_translation(translations[c.text_hash]),
        )
        for c in clauses
    ]
